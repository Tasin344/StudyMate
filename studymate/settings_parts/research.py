"""Settings for: the classmate study (apps/research).

A two-arm randomised study inside StudyMate: does the root-cause repair make
students learn more than a plain "review your weakest topic" suggestion?
See docs/research/protocol.md.  The helpers ``env_bool``, ``env_int`` and
``env_float`` come from the settings namespace.
"""


def apply(ns: dict) -> None:
    env_int = ns["env_int"]

    ns["INSTALLED_APPS"].append("apps.research")

    #: Concepts with a definition a course needs before its student can join
    #: (a multiple-choice item needs the right answer plus three distractors).
    ns["RESEARCH_MIN_CONCEPTS"] = max(4, env_int("RESEARCH_MIN_CONCEPTS", 4))
    #: Size of the permuted blocks of the stratified randomisation (a multiple
    #: of the number of arms; 4 = two of each arm per block).
    ns["RESEARCH_BLOCK_SIZE"] = max(2, env_int("RESEARCH_BLOCK_SIZE", 4))
    #: Bootstrap resamples behind the effect-size confidence intervals.
    ns["RESEARCH_BOOTSTRAP"] = max(200, env_int("RESEARCH_BOOTSTRAP", 2000))

    ns["REST_FRAMEWORK"]["DEFAULT_THROTTLE_RATES"].update(
        {
            # Joining, submitting a test and withdrawing (a handful per student).
            "research": f"{env_int('RATE_LIMIT_RESEARCH', 60)}/hour",
        }
    )
