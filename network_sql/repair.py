"""Retry only a recognized query mistake, without sending raw database diagnostics."""
import re


class CorrectableQueryError(ValueError):
    """A database error for which a different SELECT may resolve the problem."""


def correction_prompt(messages, sql, error):
    if not isinstance(error, CorrectableQueryError):
        raise ValueError("This failure cannot be retried.")
    if not re.match(r"^\s*(SELECT|WITH)\b", sql, re.I):
        raise ValueError("Only SELECT statements can be corrected.")
    return [*messages, {"role": "assistant", "content": sql},
            {"role": "user", "content": (
                f"The previous SELECT failed. {error} Correct it within the same schema and "
                "preserve the original question. Return one SELECT without Markdown or return "
                "UNSUPPORTED if the schema cannot answer the question."
            )}]
