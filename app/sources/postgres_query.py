# AI contribution: 50% or more AI-generated
"""Parse and regenerate the SELECT that will actually be sent to PostgreSQL."""

from typing import cast

from sqlglot import ErrorLevel, exp, parse
from sqlglot.errors import SqlglotError


def select_query(query: str) -> str:
    """Return one read-only SELECT, or a fixed error without SQL diagnostics.

    This is a syntax boundary, not a sandbox for database function privileges.
    Regeneration removes comments and PostgreSQL lexical ambiguities from the
    executed text. Server read-only mode and deadlines are separate defenses.
    """
    try:
        statements = [
            tree
            for tree in parse(
                query,
                read="postgres",
                error_level=ErrorLevel.RAISE,
                error_message_context=0,
            )
            if tree is not None and not isinstance(tree, exp.Semicolon)
        ]
        if len(statements) != 1:
            raise ValueError("Expected one SELECT")
        tree = statements[0]
        while isinstance(tree, exp.Subquery):
            tree = cast(exp.Expression, tree.this)
        if not isinstance(tree, (exp.Select, exp.SetOperation)):
            raise ValueError("Expected a SELECT")
        if any(
            isinstance(node, (exp.DML, exp.DDL, exp.Command, exp.Into, exp.Lock))
            for node in tree.walk()
        ):
            raise ValueError("Modifying or locking SQL")
        return tree.sql(
            dialect="postgres", comments=False, unsupported_level=ErrorLevel.RAISE
        )
    except (SqlglotError, ValueError, RecursionError):
        raise ValueError(
            "Use one SELECT without modifying CTEs, INTO or row locks."
        ) from None
