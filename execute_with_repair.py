import json

from execute_generated import (
    SQLExecutionError,
    execute_generated_sql,
)
from repair_sql import (
    SQLRepairError,
    can_attempt_repair,
    repair_sql,
)
from validate_sql import SQLValidationError


def execute_with_repair(
    question,
    sql,
    parameters=None,
    *,
    history=None,
    context=None,
    on_progress=None,
):
    """
    Exécute le SQL avec au plus une proposition de correction.

    Les paramètres d'origine sont conservés.
    """

    if isinstance(parameters, dict):
        parameters = dict(parameters)

    try:
        result = execute_generated_sql(
            sql,
            parameters,
        )

    except (
        SQLValidationError,
        SQLExecutionError,
    ) as initial_error:

        if not can_attempt_repair(initial_error):
            raise

        if on_progress:
            on_progress(
                f"Erreur {initial_error.code}. "
                "Correction SQL - tentative 1/1..."
            )

        # Un seul appel de correction.
        # Cette fonction ne se rappelle jamais.
        correction = repair_sql(
            question,
            sql,
            parameters or {},
            initial_error,
            history=history,
            context=context,
        )

        if correction.status != "repaired":
            message = (
                correction.clarification_question
                or correction.explanation
            )

            raise SQLRepairError(
                message,
                code=(
                    "REPAIR_"
                    + correction.status.upper()
                ),
            )

        if (
            not correction.sql
            or correction.sql.strip() == sql.strip()
        ):
            raise SQLRepairError(
                "La proposition ne modifie pas "
                "la requête en échec.",
                code="REPAIR_UNCHANGED",
            )

        try:
            # Revalidation complète :
            # SQL, droits, paramètres, dates et exécution.
            result = execute_generated_sql(
                correction.sql,
                parameters,
            )

        except (
            SQLValidationError,
            SQLExecutionError,
        ) as corrected_error:

            raise SQLRepairError(
                "Correction refusée "
                f"[{corrected_error.code}] : "
                f"{corrected_error}. "
                "Arrêt après une tentative de correction.",
                code="REPAIR_REJECTED",
            ) from corrected_error

        result.update({
            "repair_attempted": True,
            "repair_succeeded": True,
            "original_sql": sql,
            "initial_error": {
                "code": initial_error.code,
                "message": str(initial_error),
            },
            "repair_explanation": correction.explanation,
        })

        return result

    result.update({
        "repair_attempted": False,
        "repair_succeeded": False,
        "original_sql": sql,
        "initial_error": None,
        "repair_explanation": None,
    })

    return result


def main():
    from generate_sql import generate_sql

    print(
        "Génération → contrôles → "
        "correction éventuelle → résultat"
    )

    question = input("\nTa question : ").strip()

    if not question:
        return

    proposal = generate_sql(question)

    if proposal.status != "ready":
        print(
            "\nAssistant :",
            proposal.clarification_question
            or proposal.explanation,
        )
        return

    parameters = {
        item.name: item.value
        for item in proposal.parameters
    }

    result = execute_with_repair(
        question,
        proposal.sql,
        parameters,
        context={
            "explanation": proposal.explanation,
            "assumptions": proposal.assumptions,
        },
        on_progress=print,
    )

    if result["repair_succeeded"]:
        print("\nSQL initial refusé :")
        print(result["original_sql"])

        print("\nCorrection validée techniquement :")
        print(result["repair_explanation"])

    else:
        print("\nAucune correction nécessaire.")

    print("\nSQL exécuté :")
    print(result["sql"])

    print("\nParamètres :")
    print(
        json.dumps(
            result["parameters"],
            ensure_ascii=False,
            indent=2,
        )
    )

    print("\nRésultats :")
    print(
        json.dumps(
            {
                "columns": result["columns"],
                "rows": result["rows"],
            },
            ensure_ascii=False,
            indent=2,
        )
    )

    for warning in result["warnings"]:
        print(f"\nAttention : {warning}")

    print(
        "\nLa justesse métier reste à vérifier."
    )


if __name__ == "__main__":
    try:
        main()

    except (
        SQLValidationError,
        SQLExecutionError,
        SQLRepairError,
    ) as error:
        print(
            f"\nArrêt [{error.code}] : {error}"
        )

    except KeyboardInterrupt:
        print("\nOpération interrompue.")

    except Exception as error:
        print(
            "\nErreur technique : "
            f"{type(error).__name__}. {error}"
        )