"""Opt-in tasks: add them with ns.add_task(bg_tasks.extras.docs)."""

from invoke import task

from . import _util
from ._util import quote


@task
def docs(c):
    """Build the C++ documentation with poxy (`poxy docs`, the docs_dir setting)."""
    s = _util.settings(c)
    _util.run(c, s, f"poxy {quote(s.docs_dir)}")
