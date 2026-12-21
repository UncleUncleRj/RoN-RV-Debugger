"""Code Mode's sandbox: an agent's TypeScript program, transpiled and run in a fresh V8 context.

The program reaches the game only through `__bridge(path, argsJson)`, which the API prelude
(`codeapi.prelude_js()`) wraps as `game.state()`, `input.click({...})` and the rest. Calls go to the
Python bridge one at a time in call order, even under `Promise.all`, because inputs must reach the
game in the order the program made them.

Time limit: V8 runs promise continuations outside the evaluation mini-racer can cancel, so a busy loop
after an `await` cannot be stopped from outside. The transpiler therefore puts a guard at the top of
every loop body that throws once the run's deadline has passed; cancelling the evaluation covers the
rest. A bridge call still running at the limit is left to finish in its own thread, and `pending()`
names it until it does.
"""
import asyncio
import json
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable

import codeapi
import codedeps

_WRAP_HEAD = 'async function __main(args) {\n'
_WRAP_TAIL = '\n}\n'
MAX_LOG_LINES = 1000
_POLL_S = 0.05          # how often a waiting run checks the memory limit
_LOG_READ_S = 1.0       # how long the logs may take to read back after a run

# Loaded into the compiler's context after typescript.js: a transpile that also guards every loop.
_TRANSPILER_JS = r"""
var ts = module.exports;
function __guardLoops(context) {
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
  return (sf) => ts.visitNode(sf, visit);
}
function __transpile(src) {
  const out = ts.transpileModule(src, {reportDiagnostics: true, transformers: {before: [__guardLoops]},
                                       compilerOptions: {target: ts.ScriptTarget.ES2022}});
  const diags = (out.diagnostics || []).map((d) => {
    const at = d.file && d.start !== undefined ? d.file.getLineAndCharacterOfPosition(d.start) : {line: 0, character: 0};
    return [at.line, at.character, ts.flattenDiagnosticMessageText(d.messageText, '\n')];
  });
  return JSON.stringify([out.outputText, diags]);
}
"""

# Run before the prelude in each program's context: console, sleep, the loop guard and the entry point.
_RUNTIME_JS = r"""
(() => {
  const logs = []; let dropped = 0; let dead = false; let ticks = 0; let deadline = Infinity;
  const text = (a) => {
    if (typeof a === 'string') return a;
    if (a instanceof Error) return String(a);
    try { const s = JSON.stringify(a); return s === undefined ? String(a) : s; } catch { return String(a); }
  };
  const log = (...a) => { if (logs.length < %(max)d) logs.push(a.map(text).join(' ')); else dropped++; };
  class TimeLimit extends Error {}
  globalThis.console = {log, info: log, warn: log, error: log};
  globalThis.sleep = (ms) => new Promise((r) => setTimeout(r, Number(ms) || 0));
  globalThis.__guard = () => {
    if (dead || ((++ticks & 1023) === 0 && Date.now() > deadline && (dead = true))) throw new TimeLimit('time limit');
  };
  const outcome = (e) => {
    if (e instanceof TimeLimit || dead) return {t: true};
    if (typeof ApiError !== 'undefined' && e instanceof ApiError) return {e: e.message};
    return {e: e instanceof Error ? String(e) : 'uncaught: ' + text(e)};
  };
  Object.defineProperty(globalThis, '__rt', {value: Object.freeze({
    start(argsJson, ms) {
      deadline = Date.now() + ms;
      let p;
      try { p = __main(JSON.parse(argsJson)); } catch (e) { p = Promise.reject(e); }
      return p.then((v) => {
        try { return JSON.stringify({v: v === undefined ? null : v, t: dead}); }
        catch (e) { return JSON.stringify({e: 'the return value is not JSON: ' + String(e)}); }
      }, (e) => JSON.stringify(outcome(e)));
    },
    logs() { return JSON.stringify([logs, dropped]); },
  })});
})();
""" % {'max': MAX_LOG_LINES}


@dataclass
class RunResult:
    value: Any = None
    logs: list[str] = field(default_factory=list)
    error: str | None = None
    timed_out: bool = False
    ms: int = 0


_compiler = None
_compiler_lock = threading.Lock()

_pending = {}               # token -> path of a bridge call whose thread is still running
_pending_lock = threading.Lock()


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
    lines = code.count('\n') + 1
    with _compiler_lock:
        js, diags = json.loads(_get_compiler().eval('__transpile(%s)' % json.dumps(_WRAP_HEAD + code + _WRAP_TAIL)))
    return js, ['line %d, col %d: %s' % (max(1, min(line, lines)), col + 1, msg) for line, col, msg in diags]


def pending():
    """The path of a bridge call still running from an earlier program, else None."""
    with _pending_lock:
        return next(iter(_pending.values()), None)


def _answer(bridge, path, args_json):
    """The bridge's answer as JSON; never raises, since a Python exception would reach JS as a traceback."""
    try:
        return json.dumps(bridge(path, json.loads(args_json)))
    except Exception as e:  # noqa: BLE001  any failure becomes the program's ApiError
        return json.dumps({'e': '%s: %s' % (type(e).__name__, e)})


def _call_in_thread(bridge, path, args_json):
    """An asyncio future for the bridge's answer, computed in a thread that nobody waits for at exit."""
    loop = asyncio.get_running_loop()
    fut = loop.create_future()
    token = object()
    with _pending_lock:
        _pending[token] = path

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


async def _run_js(mod, js, bridge, timeout_ms, memory_mb, args, result):
    lock = asyncio.Lock()

    async def py_bridge(path, args_json):
        async with lock:
            return await _call_in_thread(bridge, path, args_json)

    with mod.mini_racer() as mr:
        mr.set_hard_memory_limit(memory_mb << 20)
        async with mr.wrap_py_function(py_bridge) as js_bridge:
            mr.eval('(f) => { globalThis.__bridge = f; }')(js_bridge)
            mr.eval(_RUNTIME_JS)
            mr.eval(codeapi.prelude_js())
            try:
                await asyncio.wait_for(_drive(mr, js, args, timeout_ms, result), timeout_ms / 1000)
            except TimeoutError:
                result.timed_out = True
            except mod.JSOOMException:
                pass
            except mod.JSEvalException as e:
                result.error = _first_line(e)
            if mr.was_hard_memory_limit_reached():
                result.timed_out = False
                result.value = None
                result.error = 'JavaScript memory limit reached (%d MB)' % memory_mb
            await _read_logs(mr, result)


async def _drive(mr, js, args, timeout_ms, result):
    await mr.eval_cancelable(js)
    done = await mr.eval_cancelable('__rt.start(%s, %d)' % (json.dumps(json.dumps(args)), timeout_ms))
    waiter = asyncio.ensure_future(done)
    try:
        while not waiter.done():
            await asyncio.wait({waiter}, timeout=_POLL_S)
            if mr.was_hard_memory_limit_reached():
                return
        out = json.loads(waiter.result())
    finally:
        waiter.cancel()
    if out.get('t'):
        result.timed_out = True
    elif 'e' in out:
        result.error = out['e']
    else:
        result.value = out.get('v')


async def _read_logs(mr, result):
    try:
        logs, dropped = json.loads(await asyncio.wait_for(mr.eval_cancelable('__rt.logs()'), _LOG_READ_S))
    except Exception:  # noqa: BLE001  logs are best effort once a run was stopped
        return
    if dropped:
        logs = logs[:MAX_LOG_LINES - 1] + ['(%d more log lines dropped)' % (dropped + 1)]
    result.logs = logs


def run(code: str, bridge: Callable[[str, dict], dict], timeout_ms: int = 60000, memory_mb: int = 128,
        args=None) -> RunResult:
    """Run one program in a fresh V8 context and return its value, logs, error and timing."""
    t0 = time.perf_counter()
    result = RunResult()
    js, diags = transpile(code)
    if diags:
        result.error = '; '.join(diags)
    else:
        asyncio.run(_run_js(codedeps.mini_racer(), js, bridge, timeout_ms, memory_mb, args, result))
    result.ms = int((time.perf_counter() - t0) * 1000)
    return result
