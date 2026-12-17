import json
import sqlite3
import sys
from pathlib import Path

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError, TokenError


ROOT = Path(__file__).resolve().parent
DB_PATH = ROOT / "data" / "Chinook_Sqlite.sqlite"
SCHEMA_PATH = ROOT / "knowledge" / "schema.json"

ALLOWED_FUNCTIONS = {
    "sum", "count", "avg", "min", "max", "round", "abs",
    "coalesce", "ifnull", "nullif", "lower", "upper", "length",
    "substr", "substring", "trim", "ltrim", "rtrim", "replace",
    "instr", "like", "date", "datetime", "strftime",
    "julianday", "unixepoch",
}

BLOCKED_NODE_TYPES = {
    "insert", "update", "delete", "merge", "create", "drop",
    "alter", "into", "command", "pragma", "attach", "detach",
    "transaction", "commit", "rollback", "copy", "grant",
    "revoke", "execute",
}


class SQLValidationError(ValueError):
    def __init__(
        self,
        message,
        *,
        code="VALIDATION_POLICY",
        repairable=False,
    ):
        super().__init__(message)
        self.code = code
        self.repairable = repairable


def can_repair_parse(sql):
    """
    Détermine prudemment si une erreur d'analyse peut être
    proposée à une future étape de correction.

    Cela n'autorise jamais l'exécution de la requête.
    """
    blocked_tokens = {
        "INSERT", "UPDATE", "DELETE", "MERGE", "CREATE", "DROP",
        "ALTER", "INTO", "COMMAND", "PRAGMA", "ATTACH", "DETACH",
        "BEGIN", "COMMIT", "ROLLBACK", "COPY", "GRANT", "REVOKE",
        "EXECUTE",
    }

    try:
        tokens = sqlglot.tokenize(sql, read="sqlite")
    except (TokenError, RecursionError):
        return False

    if not tokens:
        return False

    if tokens[0].token_type.name not in {"SELECT", "WITH"}:
        return False

    if any(
        token.token_type.name in blocked_tokens
        for token in tokens
    ):
        return False

    # Un éventuel point-virgule doit être le dernier jeton.
    return all(
        token.token_type.name != "SEMICOLON"
        for token in tokens[:-1]
    )


def classify_sqlite_error(error):
    """
    Retourne :
        (code_erreur, correction_sql_envisageable)

    Les refus d'accès, blocages et interruptions ne sont
    pas envoyés à une correction SQL.
    """
    primary_code = (
        getattr(error, "sqlite_errorcode", 0) or 0
    ) & 255

    message = str(error).casefold()

    if (
        primary_code in {
            sqlite3.SQLITE_AUTH,
            sqlite3.SQLITE_PERM,
            sqlite3.SQLITE_READONLY,
        }
        or "not authorized" in message
        or "prohibited" in message
    ):
        return "ACCESS_DENIED", False

    if primary_code in {
        sqlite3.SQLITE_BUSY,
        sqlite3.SQLITE_LOCKED,
    }:
        return "DATABASE_BUSY", False

    if primary_code == sqlite3.SQLITE_INTERRUPT:
        return "SQL_INTERRUPTED", False

    if primary_code == sqlite3.SQLITE_ERROR:
        if message.startswith("no such column:"):
            return "UNKNOWN_COLUMN", True

        if message.startswith("no such table:"):
            return "UNKNOWN_TABLE", True

        if message.startswith("ambiguous column name:"):
            return "AMBIGUOUS_COLUMN", True

        if (
            "syntax error" in message
            or "incomplete input" in message
        ):
            return "SQL_SYNTAX", True

    return "SQLITE_ERROR", False


def open_controlled_connection():
    """
    Ouvre SQLite en lecture seule avec un contrôle
    des tables, colonnes et fonctions autorisées.
    """
    if not DB_PATH.is_file():
        raise FileNotFoundError(DB_PATH)

    schema = json.loads(
        SCHEMA_PATH.read_text(encoding="utf-8-sig")
    )

    allowed_columns = {
        table_name.casefold(): {
            column["name"].casefold()
            for column in table_info["columns"]
        }
        for table_name, table_info in schema["tables"].items()
    }

    connection = sqlite3.connect(
        DB_PATH.as_uri() + "?mode=ro",
        uri=True,
    )

    try:
        connection.execute("PRAGMA query_only = ON")

        def authorizer(action, arg1, arg2, database, source):
            if action == sqlite3.SQLITE_SELECT:
                return sqlite3.SQLITE_OK

            if action == sqlite3.SQLITE_READ:
                table = (arg1 or "").casefold()
                column = (arg2 or "").casefold()

                if database not in {None, "main"}:
                    return sqlite3.SQLITE_DENY

                if table not in allowed_columns:
                    return sqlite3.SQLITE_DENY

                if (
                    column
                    and column not in allowed_columns[table]
                ):
                    return sqlite3.SQLITE_DENY

                return sqlite3.SQLITE_OK

            if action == sqlite3.SQLITE_FUNCTION:
                function_name = (
                    arg2 or arg1 or ""
                ).casefold()

                if function_name in ALLOWED_FUNCTIONS:
                    return sqlite3.SQLITE_OK

                return sqlite3.SQLITE_DENY

            return sqlite3.SQLITE_DENY

        connection.set_authorizer(authorizer)
        return connection

    except Exception:
        connection.close()
        raise


def validate_sql(sql, parameters=None):
    """
    Vérifie la structure, les paramètres et la préparation
    SQLite sans exécuter le calcul demandé.
    """
    if not isinstance(sql, str) or not sql.strip():
        raise SQLValidationError("Requête vide.")

    if len(sql) > 10_000:
        raise SQLValidationError(
            "Requête trop longue pour ce prototype."
        )

    if parameters is None:
        parameters = {}

    if not isinstance(parameters, dict):
        raise SQLValidationError(
            "Les paramètres doivent être un dictionnaire."
        )

    if any(
        not isinstance(name, str)
        for name in parameters
    ):
        raise SQLValidationError(
            "Les noms de paramètres doivent être des chaînes."
        )

    try:
        statements = sqlglot.parse(sql, read="sqlite")

    except ParseError as error:
        raise SQLValidationError(
            "Structure SQL non reconnue.",
            code="SQL_SYNTAX",
            repairable=can_repair_parse(sql),
        ) from error

    except TokenError as error:
        raise SQLValidationError(
            "Le texte SQL ne peut pas être analysé.",
            code="SQL_TOKENIZATION",
        ) from error

    except RecursionError as error:
        raise SQLValidationError(
            "Requête trop complexe pour l'analyse.",
            code="SQL_COMPLEXITY",
        ) from error

    if len(statements) != 1 or statements[0] is None:
        raise SQLValidationError(
            "Une seule instruction SQL est autorisée."
        )

    tree = statements[0]

    if not isinstance(tree, exp.Select):
        raise SQLValidationError(
            "Seule une requête SELECT est autorisée."
        )

    nodes = list(tree.walk())

    if len(nodes) > 1_500:
        raise SQLValidationError(
            "Requête trop complexe pour ce prototype.",
            code="SQL_COMPLEXITY",
        )

    for node in nodes:
        if node.key in BLOCKED_NODE_TYPES:
            raise SQLValidationError(
                f"Construction SQL interdite : {node.key}."
            )

        if (
            isinstance(node, exp.With)
            and node.args.get("recursive")
        ):
            raise SQLValidationError(
                "Les CTE récursives sont interdites."
            )

        if isinstance(node, exp.Table):
            if (
                node.catalog
                or (
                    node.db
                    and node.db.casefold() != "main"
                )
            ):
                raise SQLValidationError(
                    "Accès à une autre base interdit."
                )

        if (
            isinstance(node, exp.Star)
            and not isinstance(node.parent, exp.Count)
        ):
            raise SQLValidationError(
                "SELECT * est interdit : précise les colonnes."
            )

    expected_parameters = set()

    for placeholder in tree.find_all(exp.Placeholder):
        name = placeholder.this

        if not isinstance(name, str) or not name:
            raise SQLValidationError(
                "Utilise des paramètres nommés comme :date_start."
            )

        expected_parameters.add(name)

    if any(
        isinstance(node, exp.Parameter)
        for node in nodes
    ):
        raise SQLValidationError(
            "Seuls les paramètres nommés avec ':' "
            "sont pris en charge."
        )

    provided_parameters = set(parameters)

    if expected_parameters != provided_parameters:
        missing = sorted(
            expected_parameters - provided_parameters
        )
        extra = sorted(
            provided_parameters - expected_parameters
        )

        raise SQLValidationError(
            f"Paramètres manquants : {missing}. "
            f"Paramètres supplémentaires : {extra}.",
            code="PARAMETERS_MISMATCH",
            repairable=True,
        )

    warnings = []
    limit = tree.args.get("limit")

    if limit is None:
        warnings.append(
            "Pas de LIMIT global : l'exécuteur devra plafonner "
            "le nombre de lignes renvoyées."
        )
    else:
        value = limit.expression

        if (
            not isinstance(value, exp.Literal)
            or value.is_string
            or not str(value.this).isdigit()
        ):
            raise SQLValidationError(
                "LIMIT doit être un entier littéral."
            )

        if not 1 <= int(value.this) <= 100:
            raise SQLValidationError(
                "LIMIT doit être compris entre 1 et 100."
            )

    connection = None

    try:
        connection = open_controlled_connection()

        connection.execute(
            "EXPLAIN QUERY PLAN " + sql,
            parameters,
        ).fetchall()

    except sqlite3.Error as error:
        code, repairable = classify_sqlite_error(error)

        raise SQLValidationError(
            f"Préparation SQLite refusée : {error}",
            code=code,
            repairable=repairable,
        ) from error

    finally:
        if connection is not None:
            connection.close()

    return {
        "sql": sql,
        "parameters": dict(parameters),
        "warnings": warnings,
    }


def self_test():
    cases = [
        (
            "Comptage autorisé",
            "SELECT COUNT(*) FROM Invoice",
            {},
            True,
        ),
        (
            "Dates paramétrées autorisées",
            "SELECT SUM(Total) FROM Invoice "
            "WHERE InvoiceDate >= :start "
            "AND InvoiceDate < :end",
            {
                "start": "2010-01-01",
                "end": "2011-01-01",
            },
            True,
        ),
        (
            "CTE de lecture autorisée",
            "WITH totals AS ("
            "SELECT CustomerId, SUM(Total) AS amount "
            "FROM Invoice GROUP BY CustomerId"
            ") "
            "SELECT CustomerId, amount FROM totals LIMIT 5",
            {},
            True,
        ),
        (
            "Suppression bloquée",
            "DELETE FROM Invoice",
            {},
            False,
        ),
        (
            "Deux instructions bloquées",
            "SELECT COUNT(*) FROM Invoice; "
            "DELETE FROM Invoice",
            {},
            False,
        ),
        (
            "Colonne inexistante bloquée",
            "SELECT UnknownColumn FROM Invoice LIMIT 5",
            {},
            False,
        ),
        (
            "Paramètre manquant bloqué",
            "SELECT Total FROM Invoice "
            "WHERE CustomerId = :id LIMIT 5",
            {},
            False,
        ),
        (
            "Fonction dangereuse bloquée",
            "SELECT load_extension(:path)",
            {"path": "example"},
            False,
        ),
        (
            "Table système bloquée",
            "SELECT name FROM sqlite_master LIMIT 5",
            {},
            False,
        ),
        (
            "Lecture globale bloquée",
            "SELECT * FROM Customer LIMIT 5",
            {},
            False,
        ),
        (
            "Limite excessive bloquée",
            "SELECT InvoiceId FROM Invoice LIMIT 1000",
            {},
            False,
        ),
    ]

    failures = 0

    for name, sql, parameters, expected in cases:
        try:
            validate_sql(sql, parameters)
            accepted = True

        except SQLValidationError:
            accepted = False

        if accepted == expected:
            print(f"OK : {name}")
        else:
            failures += 1
            print(f"ÉCHEC : {name}")

    print(
        f"\nBilan : {len(cases) - failures}/"
        f"{len(cases)} tests réussis."
    )

    if failures:
        raise SystemExit(1)


def main():
    from generate_sql import generate_sql

    question = input("Ta question : ").strip()

    if not question:
        return

    proposal = generate_sql(question)

    if proposal.status != "ready":
        print(
            proposal.clarification_question
            or proposal.explanation
        )
        return

    parameters = {
        item.name: item.value
        for item in proposal.parameters
    }

    try:
        result = validate_sql(proposal.sql, parameters)

    except SQLValidationError as error:
        print(
            f"\nVALIDATION REFUSÉE [{error.code}] : {error}"
        )
        print(
            f"Correction SQL envisageable : {error.repairable}"
        )
        return

    print(
        "\nCONTRÔLES TECHNIQUES RÉUSSIS — SQL NON EXÉCUTÉ"
    )

    print("\nSQL :")
    print(result["sql"])

    print("\nParamètres :")
    print(
        json.dumps(
            result["parameters"],
            ensure_ascii=False,
            indent=2,
        )
    )

    for warning in result["warnings"]:
        print(f"\nAttention : {warning}")

    print(
        "\nLa justesse métier du calcul reste à vérifier."
    )


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        self_test()
    else:
        main()