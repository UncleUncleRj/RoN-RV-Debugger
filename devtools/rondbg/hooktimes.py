"""Call times of timed hooks (trace / count with time): the Frida side's record (hooks/probes.js timesOut: calls,
total, min, max, the slowest calls, a sample of the durations) as a summary and its lines."""
import statistics


def _pct(sorted_vals, q):
    """The q quantile (0..1) of sorted values, nearest rank; 0 for none."""
    if not sorted_vals:
        return 0.0
    k = min(len(sorted_vals) - 1, max(0, int(round(q * (len(sorted_vals) - 1)))))
    return float(sorted_vals[k])


def summarize(t):
    """{calls, total_ms, mean_us, median_us, p90_us, min_us, max_us, slowest, sampled} from a timesOut record
    (None: no timed calls recorded). The median and p90 come from the kept durations: every call's, or a uniform
    sample of them when sampled is true."""
    if not t:
        return None
    calls = int(t.get('calls') or 0)
    vals = sorted(float(v) for v in (t.get('sample') or []))
    total = float(t.get('total_us') or 0.0)
    return {'calls': calls,
            'total_ms': total / 1000.0,
            'mean_us': total / calls if calls else 0.0,
            'median_us': float(statistics.median(vals)) if vals else 0.0,
            'p90_us': _pct(vals, 0.9),
            'min_us': float(t.get('min_us') or 0.0),
            'max_us': float(t.get('max_us') or 0.0),
            'slowest': list(t.get('slow') or []),
            'sampled': bool(t.get('sampled'))}


def us_text(us):
    """A duration: '35.4 us', '1,604 us' (from 1 ms), '118.2 ms' (from 100 ms)."""
    if us >= 100000:
        return '%.1f ms' % (us / 1000.0)
    if us >= 1000:
        return '{:,.0f} us'.format(us)
    return '%.1f us' % us


def lines(s, call_text=None):
    """The summary's lines, each indented two spaces; call_text(entry) -> a slowest call's text after its time
    ('#i f<frame>' by default)."""
    if not s:
        return ['  timing: no timed calls']
    out = ['  timing: %d calls, total %.1f ms, mean %s, median %s, p90 %s, max %s%s' % (
        s['calls'], s['total_ms'], us_text(s['mean_us']), us_text(s['median_us']), us_text(s['p90_us']),
        us_text(s['max_us']), ' (median of a sample)' if s['sampled'] else '')]
    if s['slowest']:
        out.append('  slowest %d:' % len(s['slowest']))
        for e in s['slowest']:
            rest = call_text(e) if call_text else '#%d f%d' % (e.get('i', 0), e.get('frame', -1))
            out.append('    %10s  %s' % (us_text(float(e.get('us', 0))), rest))
    return out
