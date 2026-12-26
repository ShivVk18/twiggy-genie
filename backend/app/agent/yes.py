"""Is this message a clear yes to an order? Only then can an order be placed.

Every word must be known, so anything added ("yes but make it two") is not a clear yes. When in
doubt the answer is no, and Genie asks again.
"""

import re

LONGEST = 60  # characters. A clear yes is short, and this keeps the pattern below fast

# Enough on their own. "ok" and "great" are not here: they can mean just "I see".
_YES = (
    r"ye+s+|yeah|yep|yup|sure|confirm(ed)?|proceed|go ahead|do it|"
    r"(place|confirm) (it|(the |my |this )?order)|order it|"
    r"ha+n( ?ji)?|ji ha+n|bilkul|(order )?kar ?do|"
    r"हाँ|हां|जी हाँ|जी हां|कर दो"
)
# Allowed around a yes.
_EXTRA = r"ok|okay|please|plz|pls|now|genie|bhai|ji|thanks|thank you|great|perfect|theek hai"
_CLEAR_YES = re.compile(rf"(({_EXTRA}) )*({_YES})( ({_YES}|{_EXTRA}))*")


def is_clear_yes(message: str) -> bool:
    if len(message) > LONGEST:
        return False
    # Any other sign stays, and then nothing matches: "yes?" is a question.
    words = re.sub(r"[\s.,!👍🙏✅😊🙂]+", " ", message.lower()).strip()
    return _CLEAR_YES.fullmatch(words) is not None
