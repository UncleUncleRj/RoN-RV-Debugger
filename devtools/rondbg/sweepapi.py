"""The `sweep.*` API calls of Code Mode (seed sweeps), as handlers for CodeOps.EXTRA_CALLS.

These calls are not tools, so check_args does not see them: each handler checks the argument object's keys here,
and the op (sweepops.py) checks their values; a ValueError becomes the program's ApiError.
"""
from memoryapi import _args

START_ARGS = ('seeds', 'count', 'start', 'minutes', 'until_end', 'load_only', 'collect')


def start(ops, args):
    return ops.op_sweep_start(**_args(args, 'sweep.start', ('setup',), START_ARGS))


def status(ops, args):
    return ops.op_sweep_status(_args(args, 'sweep.status', ('id',))['id'])


def result(ops, args):
    return ops.op_sweep_result(_args(args, 'sweep.result', ('id',))['id'])


def cancel(ops, args):
    return ops.op_sweep_cancel(_args(args, 'sweep.cancel', ('id',))['id'])


CALLS = {
    'sweep.start': start,
    'sweep.status': status,
    'sweep.result': result,
    'sweep.cancel': cancel,
}
