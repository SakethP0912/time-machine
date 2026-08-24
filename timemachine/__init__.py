"""
Time Machine -- reconstructs what a specific year, place, and age felt like.

Public surface:

    from timemachine import CapsuleRequest, generate_capsule, render_capsule_html

    request = CapsuleRequest(
        location="Katy, Texas",
        birthday=date(2001, 3, 14),
        year=2011,
        theme="saturday_morning",
    )
    capsule, usage = generate_capsule(request)
    html = render_capsule_html(capsule)
"""

__version__ = "1.0.0"

from .models import Capsule, CapsuleRequest

__all__ = [
    "CapsuleRequest",
    "Capsule",
    "generate_capsule",
    "render_capsule_html",
    "__version__",
]


def __getattr__(name: str):
    """
    Lazy imports for the heavy pieces.

    Importing `timemachine` shouldn't drag in the Anthropic SDK and Jinja2
    unless you actually use them -- it keeps `python -m timemachine --help`
    instant and keeps the test suite light.
    """
    if name == "generate_capsule":
        from .agent import generate_capsule

        return generate_capsule
    if name == "render_capsule_html":
        from .render.capsule import render_capsule_html

        return render_capsule_html
    raise AttributeError(f"module 'timemachine' has no attribute {name!r}")
