"""Code Mode's sandbox: an agent's TypeScript program, transpiled and run in a fresh V8 context.

The program reaches the game only through `__bridge(path, argsJson)`, which the API prelude
(`codeapi.prelude_js()`) wraps as `game.state()`, `input.click({...})` and the rest. Calls go to the
Python bridge one at a time in call order, even under `Promise.all`, because inputs must reach the
game in the order the program made them.

Time limit: V8 runs promise continuations outside the evaluation mini-racer can cancel, so a busy loop
after an `await` cannot be stopped from outside. The transpiler therefore puts a guard at the top of
every loop body that throws once the run's deadline has passed, and cancelling the evaluation covers
code before the first `await`. The program cannot switch the guard off: it runs in strict mode (no
`with`), the runtime's names are reserved identifiers and read-only globals, the guard keeps its own
clock, and dynamic code (`eval`, the Function constructors) is removed before the program runs.
Loops and calls are bounded that way; one long builtin call (a catastrophic regular expression, a
huge string operation, WebAssembly) cannot be interrupted. For that the whole program runs on a
thread of its own: if it has not ended a short grace after its limit, `run` abandons it and returns,
and `abandoned()` counts such runs while they keep a processor core busy.

A bridge call still running at the limit is left to finish in its own thread, and `pending()` names
it until it does. Each run has an owner (run_code's programs 'code', a plan rule itself), and both counts are kept
for each, so that nobody waits for what another left behind. Logs reach Python with each bridge call and at the end,
so an abandoned run keeps the lines written up to its last call.
"""
import asyncio
import json
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable

import codedeps

_WRAP_HEAD = 'async function __main(args) { "use strict";%s\n'     # one line: the program's own begin at 1
_WRAP_TAIL = '\n}\n'
RESERVED = ('__guard', '__bridge', '__call', '__main', '__rt', '__runRoutine')
MAX_LOG_LINES = 1000
GRACE_S = 2.0           # how long past its limit a program may run before it is abandoned
_POLL_S = 0.05          # how often a waiting run checks the memory limit
_LOG_READ_S = 1.0       # how long the logs may take to read back after a run
_TIME_LIMIT = json.dumps({'e': 'time limit'})   # the answer to a call made after the run's limit
_FILE = 'program.js'     # what V8 calls the program in an error's stack
_STACK_AT = re.compile(re.escape(_FILE) + r':(\d+):(\d+)')
_PARSE_AT = re.compile(r'[^\n]*:(\d+): [^\n]*\n[^\n]*\n( *)\^')      # V8's own parser: the line, and a mark under the column
ABANDONED = ('the program did not stop at its limit and was abandoned; '
             'it may keep one processor core busy until the engine restarts')

# Loaded into the compiler's context after typescript.js: a transpile that guards every loop and
# reports the runtime's reserved names used in the agent's code, and the way back from a place in its
# JavaScript to the TypeScript.
_TRANSPILER_JS = r"""
var ts = module.exports;
function __transpile(src, headLength, reserved) {
  const found = [];
  const reservedSet = new Set(reserved);
  function guardLoops(context) {
    const f = context.factory;
    const guard = () => f.createExpressionStatement(f.createCallExpression(f.createIdentifier('__guard'), undefined, []));
    const wrap = (body) => ts.isBlock(body) ? f.updateBlock(body, [guard(), ...body.statements]) : f.createBlock([guard(), body], true);
    const visit = (node) => {
      node = ts.visitEachChild(node, visit, context);
      if (ts.isWhileStatement(node)) return f.updateWhileStatement(node, node.expression, wrap(node.statement));
      if (ts.isDoStatement(node)) return f.updateDoStatement(node, wrap(node.statement), node.expression);
      if (ts.isForStatement(node)) return f.updateForStatement(node, node.initializer, node.condition, node.incrementor, wrap(node.statement));
      if (ts.isForInStatement(node)) return f.updateForInStatement(node, node.initializer, node.expression, wrap(node.statement));
      if (ts.isForOfStatement(node)) return f.updateForOfStatement(node, node.awaitModifier, node.initializer, node.expression, wrap(node.statement));
      return node;
    };
    return (sf) => {
      const scan = (node) => {
        if (ts.isIdentifier(node) && reservedSet.has(node.text)) {
          const start = node.getStart(sf);
          if (start >= headLength) {
            const at = sf.getLineAndCharacterOfPosition(start);
            found.push([at.line, at.character, "'" + node.text + "' is reserved for the sandbox"]);
          }
        }
        ts.forEachChild(node, scan);
      };
      scan(sf);
      return ts.visitNode(sf, visit);
    };
  }
  const out = ts.transpileModule(src, {reportDiagnostics: true, transformers: {before: [guardLoops]},
                                       compilerOptions: {target: ts.ScriptTarget.ES2022, sourceMap: true}});
  const diags = (out.diagnostics || []).map((d) => {
    const at = d.file && d.start !== undefined ? d.file.getLineAndCharacterOfPosition(d.start) : {line: 0, character: 0};
    return [at.line, at.character, ts.flattenDiagnosticMessageText(d.messageText, '\n')];
  });
  const js = out.outputText.replace(/\/\/# sourceMappingURL=.*\s*$/, '');
  return JSON.stringify([js, diags.concat(found), JSON.parse(out.sourceMapText).mappings]);
}
function __locate(mappings, line, col) {
  let at = null;
  for (const m of ts.decodeMappings(mappings)) {
    if (m.generatedLine > line || (m.generatedLine === line && m.generatedCharacter > col)) break;
    if (m.generatedLine === line && m.sourceLine !== undefined) at = [m.sourceLine, m.sourceCharacter];
  }
  return JSON.stringify(at);
}
"""

# Run before the prelude in each program's context: console, sleep, the loop guard and `__rt`, the
# entry points Python calls. Everything the guard and the entry points use is captured here, before any
# program code can replace it.
_RUNTIME_JS = r"""
(() => {
  const now = Date.now.bind(Date);
  const stringify = JSON.stringify.bind(JSON), parse = JSON.parse.bind(JSON);
  const then = Promise.prototype.then;
  const AsyncFunction = (async function () {}).constructor;
  const hide = (name, value) => Object.defineProperty(globalThis, name,
    {value, writable: false, configurable: false, enumerable: false});
  let fresh = []; let kept = 0; let dropped = 0;
  let dead = false; let ticks = 0; let deadline = Infinity;
  let main = null; let reporter = null; const once = new Set();
  const first = (step) => { if (once.has(step)) throw new Error('the sandbox ' + step + ' runs once'); once.add(step); };
  const text = (a) => {
    if (typeof a === 'string') return a;
    if (a instanceof Error) return String(a);
    try { const s = stringify(a); return s === undefined ? String(a) : s; } catch { return String(a); }
  };
  const log = (...a) => { if (kept < %(max)d) { kept++; fresh.push(a.map(text).join(' ')); } else dropped++; };
  const take = () => { const out = stringify([fresh, dropped]); fresh = []; return out; };
  class TimeLimit extends Error {}
  globalThis.console = {log, info: log, warn: log, error: log};
  // mini-racer's timer fails a delay of 0 or less, so sleep waits at least 1 ms.
  globalThis.sleep = (ms) => new Promise((r) => setTimeout(r, Math.max(1, Number(ms) || 0)));
  hide('__guard', () => {
    if (dead || ((++ticks & 1023) === 0 && now() > deadline && (dead = true))) throw new TimeLimit('time limit');
  });
  // Runs code that transpile() made, so its loops are guarded. It must never receive other code.
  hide('__runRoutine', (js, args) => new AsyncFunction('args', js + '\nreturn await __main(args);')(args));
  const outcome = (e) => {
    if (e instanceof TimeLimit || dead) return {t: true};
    const s = e instanceof Error && typeof e.stack === 'string' ? e.stack : '';
    if (typeof ApiError !== 'undefined' && e instanceof ApiError) return {e: e.message, s};
    return {e: e instanceof Error ? String(e) : 'uncaught: ' + text(e), s};
  };
  const blocked = () => { throw new EvalError('dynamic code is disabled in the sandbox'); };
  hide('__rt', Object.freeze({
    connect(bridge, report) {
      first('connect');
      hide('__bridge', (p, a) => bridge(p, a, take()));
      reporter = report;
    },
    load(make) { first('load'); main = make(); },
    seal() {
      first('seal');
      const kinds = [Function, AsyncFunction, (function* () {}).constructor, (async function* () {}).constructor];
      for (const C of kinds) {
        const stub = function () { blocked(); };
        stub.prototype = C.prototype;
        Object.defineProperty(C.prototype, 'constructor', {value: stub, writable: false, configurable: false, enumerable: false});
        if (C === Function) hide('Function', stub);
      }
      hide('eval', undefined);
    },
    start(argsJson, ms) {
      first('start');
      deadline = now() + ms;
      let p;
      try { p = main(parse(argsJson)); } catch (e) { p = Promise.reject(e); }
      then.call(p, (v) => {
        try { return stringify({v: v === undefined ? null : v, t: dead}); }
        catch (e) { return stringify({e: 'the return value is not JSON: ' + String(e)}); }
      }, (e) => stringify(outcome(e))).then(reporter);
    },
    take,
  }));
})();
""" % {'max': MAX_LOG_LINES}


@dataclass
class RunResult:
    value: Any = None
    logs: list[str] = field(default_factory=list)
    error: str | None = None
    at: str = ''            # where in the program the error came up: 'line L, col C'; '' when that is not known
    timed_out: bool = False
    ms: int = 0


class _Logs:
    """Log lines as they reach Python, written to by the run's thread and read by `run`."""

    def __init__(self):
        self.lines = []
        self.dropped = 0

    def add(self, take_json):
        lines, dropped = json.loads(take_json)
        self.lines.extend(lines)
        self.dropped = dropped

    def final(self):
        lines = list(self.lines)
        if self.dropped:
            lines = lines[:MAX_LOG_LINES - 1] + ['(%d more log lines dropped)' % (self.dropped + 1)]
        return lines


_compiler = None
_compiler_lock = threading.Lock()

_pending = {}               # token -> (owner, path) of a bridge call whose thread is still running
_pending_lock = threading.Lock()

_abandoned = []             # (owner, thread) of runs that did not stop at their limit
_abandoned_lock = threading.Lock()


def _load_compiler():
    mr = codedeps.mini_racer().MiniRacer()
    mr.eval('var module = {exports: {}}, exports = module.exports;')
    mr.eval(codedeps.typescript_js().read_text(encoding='utf-8'))
    mr.eval(_TRANSPILER_JS)
    return mr


def _get_compiler():
    """The long-lived compiler context, made on first use in a thread of its own, so its event loop
    never belongs to a caller's asyncio.run that ends."""
    global _compiler
    if _compiler is None:
        made = []
        t = threading.Thread(target=lambda: made.append(_load_compiler()), name='ts-compiler', daemon=True)
        t.start()
        t.join()
        if not made:
            raise RuntimeError('the TypeScript compiler failed to load')
        _compiler = made[0]
    return _compiler


def transpile(code):
    """(JavaScript defining `async function __main(args)`, diagnostics as 'line L, col C: message')."""
    return _transpile(code)[:2]


def _transpile(code, names=()):
    """transpile's two, and the source map's mappings for _locate. names: the keys of args that are variables."""
    lines = code.count('\n') + 1
    head = _WRAP_HEAD % (' const {%s} = args;' % ', '.join(names) if names else '')
    with _compiler_lock:
        js, diags, mappings = json.loads(_get_compiler().eval('__transpile(%s, %d, %s)' % (
            json.dumps(head + code + _WRAP_TAIL), len(head), json.dumps(RESERVED))))
    return js, ['line %d, col %d: %s' % (max(1, min(line, lines)), col + 1, msg) for line, col, msg in diags], mappings


def _locate(place, mappings):
    """'line L, col C' of the program for (line, column) of the script _drive loads, both from 1; '' for None or a
    place that is not of the program's own."""
    if place is None:
        return ''
    with _compiler_lock:            # the program's JavaScript starts on the script's second line
        at = json.loads(_get_compiler().eval('__locate(%s, %d, %d)' % (json.dumps(mappings), place[0] - 2, place[1] - 1)))
    return 'line %d, col %d' % (at[0], at[1] + 1) if at and at[0] > 0 else ''


def pending(owner='code'):
    """The path of a bridge call still running from an earlier program of this owner, else None."""
    with _pending_lock:
        return next((path for who, path in _pending.values() if who == owner), None)


def abandoned_owners():
    """The owner of each abandoned run that is still running."""
    with _abandoned_lock:
        _abandoned[:] = [(who, t) for who, t in _abandoned if t.is_alive()]
        return [who for who, _t in _abandoned]


def abandoned(owner=None):
    """How many abandoned runs are still running, of all owners or of this one."""
    return sum(owner is None or who == owner for who in abandoned_owners())


def _answer(bridge, path, args_json):
    """The bridge's answer as JSON; never raises, since a Python exception would reach JS as a traceback."""
    try:
        return json.dumps(bridge(path, json.loads(args_json)))
    except BaseException as e:  # noqa: BLE001  any failure, SystemExit included, becomes the program's ApiError
        return json.dumps({'e': '%s: %s' % (type(e).__name__, e)})


def _call_in_thread(bridge, path, args_json, owner):
    """An asyncio future for the bridge's answer, computed in a thread that nobody waits for at exit."""
    loop = asyncio.get_running_loop()
    fut = loop.create_future()
    token = object()
    with _pending_lock:
        _pending[token] = owner, path

    def work():
        try:
            out = _answer(bridge, path, args_json)
        finally:
            with _pending_lock:
                _pending.pop(token, None)
        try:
            loop.call_soon_threadsafe(lambda: fut.done() or fut.set_result(out))
        except RuntimeError:
            pass        # the run already ended and its loop is closed

    threading.Thread(target=work, name='code-bridge', daemon=True).start()
    return fut


def _first_line(e):
    return (str(e).strip().splitlines() or [type(e).__name__])[0]


async def _run_js(mod, js, bridge, timeout_ms, memory_mb, args, result, logs, stopped, owner, places):
    """stopped: set once the run is past its limit; from then on no call reaches the bridge. The loop keeps running
    callbacks after the limit (reading the logs, leaving the context), and an answer or a builtin finishing then
    resumes the program, whose next call is refused here. places: takes where in the script an error came up."""
    import codeapi          # here: it is made from the tool table, whose `plan` takes rules that run in this module
    loop = asyncio.get_running_loop()
    lock = asyncio.Lock()
    outcome = loop.create_future()
    limit_at = None

    def past_limit():
        if not stopped.is_set() and limit_at is not None and loop.time() >= limit_at:
            stopped.set()
        return stopped.is_set()

    async def py_bridge(path, args_json, logs_json):
        logs.add(logs_json)
        if past_limit():
            return _TIME_LIMIT
        async with lock:
            if past_limit():        # the limit passed while an earlier call held the lock
                return _TIME_LIMIT
            return await _call_in_thread(bridge, path, args_json, owner)

    async def py_report(outcome_json):
        if not outcome.done():
            outcome.set_result(outcome_json)

    # The outcome comes back through a call from JS rather than by awaiting the program's promise,
    # because attaching to a promise is a synchronous call into V8 that would block this loop for as
    # long as the program keeps V8 busy.
    with mod.mini_racer() as mr:
        mr.set_hard_memory_limit(memory_mb << 20)
        async with mr.wrap_py_function(py_bridge) as js_bridge, mr.wrap_py_function(py_report) as js_report:
            mr.eval(_RUNTIME_JS)
            mr.eval('(b, r) => __rt.connect(b, r)')(js_bridge, js_report)
            mr.eval(codeapi.prelude_js())
            mr.eval('__rt.seal()')
            limit_at = loop.time() + timeout_ms / 1000
            try:
                await asyncio.wait_for(_drive(mr, js, args, timeout_ms, outcome, result, places), timeout_ms / 1000)
            except TimeoutError:
                result.timed_out = True
            except mod.JSOOMException:
                pass
            except mod.JSEvalException as e:
                result.error = _first_line(e)
                found = _PARSE_AT.match(str(e))
                if found:
                    places.append((int(found[1]), len(found[2]) + 1))
            if mr.was_hard_memory_limit_reached():
                result.timed_out = False
                result.value = None
                result.error = 'JavaScript memory limit reached (%d MB)' % memory_mb
            if result.timed_out:
                stopped.set()
            await _read_logs(mr, logs)


async def _drive(mr, js, args, timeout_ms, outcome, result, places):
    await mr.eval_cancelable('__rt.load(() => {\n%s\nreturn __main;\n})\n//# sourceURL=%s' % (js, _FILE))
    await mr.eval_cancelable('__rt.start(%s, %d)' % (json.dumps(json.dumps(args)), timeout_ms))
    while not outcome.done():
        await asyncio.wait({outcome}, timeout=_POLL_S)
        if mr.was_hard_memory_limit_reached():
            return
    out = json.loads(outcome.result())
    if out.get('t'):
        result.timed_out = True
    elif 'e' in out:
        result.error = out['e']
        places += [(int(line), int(col)) for line, col in _STACK_AT.findall(out.get('s') or '')[:1]]
    else:
        result.value = out.get('v')


async def _read_logs(mr, logs):
    try:
        logs.add(await asyncio.wait_for(mr.eval_cancelable('__rt.take()'), _LOG_READ_S))
    except Exception:  # noqa: BLE001  logs are best effort once a run was stopped
        pass


def _run_on_thread(js, bridge, timeout_ms, memory_mb, args, logs, owner, places):
    """The run's result, or None when it did not end a grace after its limit (then it is abandoned)."""
    result = RunResult()
    ended = threading.Event()
    stopped = threading.Event()

    def work():
        try:
            asyncio.run(_run_js(codedeps.mini_racer(), js, bridge, timeout_ms, memory_mb, args, result, logs,
                                stopped, owner, places))
        except BaseException as e:  # noqa: BLE001  the run's own failure is its result, never this thread's
            result.error = result.error or '%s: %s' % (type(e).__name__, _first_line(e))
        finally:
            ended.set()

    t = threading.Thread(target=work, name='code-run', daemon=True)
    t.start()
    if ended.wait(timeout_ms / 1000 + GRACE_S):
        return result
    stopped.set()
    with _abandoned_lock:
        _abandoned.append((owner, t))
    return None


def run(code: str, bridge: Callable[[str, dict], dict], timeout_ms: int = 60000, memory_mb: int = 128,
        args=None, owner='code', names=()) -> RunResult:
    """Run one program in a fresh V8 context and return its value, logs, error and timing. owner: whose run it is, for
    pending() and abandoned(). names: the keys of args that the program has as variables of their own."""
    t0 = time.perf_counter()
    js, diags, mappings = _transpile(code, names)
    if diags:
        result = RunResult(error='; '.join(diags))
    else:
        logs, places = _Logs(), []
        result = _run_on_thread(js, bridge, timeout_ms, memory_mb, args, logs, owner, places)
        if result is None:
            result = RunResult(error=ABANDONED, timed_out=True)
        elif result.error:
            result.at = _locate(next(iter(places), None), mappings)
        result.logs = logs.final()
    result.ms = int((time.perf_counter() - t0) * 1000)
    return result
