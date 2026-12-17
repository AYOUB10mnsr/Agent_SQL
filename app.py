import json
import time

import pandas as pd
import streamlit as st
from google.genai import errors

from charts import render_result_chart
from execute_generated import SQLExecutionError
from execute_with_repair import execute_with_repair
from generate_sql import generate_sql
from interpret_question import read_json
from repair_sql import SQLRepairError
from validate_sql import SQLValidationError


st.set_page_config(
    page_title="Agent SQL — Chinook",
    page_icon="💬",
    layout="wide",
)


def initialize_session():
    defaults = {
        "sql_messages": [],
        "sql_history": [],
        "sql_pending": None,
        "sql_error": None,
        "sql_run_requested": False,
    }

    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value


def reset_conversation():
    st.session_state.sql_messages = []
    st.session_state.sql_history = []
    st.session_state.sql_pending = None
    st.session_state.sql_error = None
    st.session_state.sql_run_requested = False


def render_message(message, message_index):
    with st.chat_message(message["role"]):
        st.write(message["text"])

        if message["role"] == "user":
            return

        for assumption in message.get("assumptions", []):
            st.info(assumption)

        result = message.get("result")

        if result is not None:
            dataframe = pd.DataFrame(
                result["rows"],
                columns=result["columns"],
            )

            table_tab, chart_tab = st.tabs([
                "Tableau",
                "Graphique",
            ])

            with table_tab:
                st.dataframe(
                    dataframe,
                    hide_index=True,
                    use_container_width=True,
                )

                if dataframe.empty:
                    st.info(
                        "Aucune ligne retournée. "
                        "Cela ne prouve pas que les données "
                        "couvrent la période demandée."
                    )

                elif dataframe.isna().all().all():
                    st.info(
                        "Aucune valeur calculable "
                        "pour cette sélection. "
                        "Les valeurs absentes ne signifient "
                        "pas automatiquement zéro."
                    )

            with chart_tab:
                try:
                    render_result_chart(
                        dataframe,
                        result,
                        key=f"sql_chart_{message_index}",
                    )

                except Exception as chart_error:
                    st.warning(
                        "Graphique indisponible "
                        f"({type(chart_error).__name__}). "
                        "Les résultats restent consultables "
                        "dans le tableau."
                    )

            for warning in result["warnings"]:
                if not warning.startswith(
                    "Pas de LIMIT global"
                ):
                    st.warning(warning)

            st.caption(
                f"{result['rows_returned']} "
                "ligne(s) affichée(s) "
                f"— calcul SQLite : "
                f"{result['seconds']:.3f} s. "
                "Affichage plafonné à 100 lignes."
            )

            repaired = result.get(
                "repair_succeeded",
                False,
            )

            if repaired:
                st.info(
                    "Une correction technique du SQL "
                    "a été appliquée avant le calcul."
                )

            with st.expander(
                "Voir le calcul et la requête SQL"
            ):
                st.write(message["explanation"])

                if repaired:
                    initial_error = (
                        result.get("initial_error")
                        or {}
                    )

                    st.caption(
                        "Erreur initiale : "
                        + initial_error.get(
                            "code",
                            "non précisée",
                        )
                    )

                    st.write("SQL initial refusé")
                    st.code(
                        result["original_sql"],
                        language="sql",
                    )

                st.write("SQL exécuté")
                st.code(
                    result["sql"],
                    language="sql",
                )

                st.write("Paramètres")
                st.json(result["parameters"])

                st.caption(
                    "Les contrôles techniques "
                    "ne garantissent pas la justesse "
                    "de l'interprétation métier."
                )

        if "seconds" in message:
            st.caption(
                "Temps de réponse : "
                f"{message['seconds']:.1f} s"
            )


def process_question(question):
    started = time.perf_counter()
    history = list(st.session_state.sql_history)

    with st.status(
        "Analyse de votre question…",
        expanded=True,
    ) as status:

        proposal = generate_sql(
            question,
            history=history,
        )

        result = None
        explanation = proposal.explanation
        assumptions = list(proposal.assumptions)

        used_proposal = proposal.model_dump(
            mode="json"
        )

        if proposal.status == "clarification":
            answer = (
                proposal.clarification_question
                or proposal.explanation
            )

        elif proposal.status == "unsupported":
            answer = proposal.explanation

        elif proposal.status == "ready":
            status.update(
                label=(
                    "Vérification et calcul "
                    "des résultats…"
                )
            )

            parameters = {
                item.name: item.value
                for item in proposal.parameters
            }

            def show_progress(message):
                status.update(
                    label=message,
                    state="running",
                    expanded=True,
                )

            try:
                result = execute_with_repair(
                    question=question,
                    sql=proposal.sql,
                    parameters=parameters,
                    history=history,
                    context={
                        "explanation": proposal.explanation,
                        "assumptions": proposal.assumptions,
                    },
                    on_progress=show_progress,
                )

            except SQLRepairError as repair_error:
                if repair_error.code not in {
                    "REPAIR_CLARIFICATION",
                    "REPAIR_UNSUPPORTED",
                }:
                    raise

                answer = str(repair_error)
                explanation = answer
                assumptions = []

                needs_clarification = (
                    repair_error.code
                    == "REPAIR_CLARIFICATION"
                )

                used_proposal.update({
                    "status": (
                        "clarification"
                        if needs_clarification
                        else "unsupported"
                    ),
                    "sql": None,
                    "parameters": [],
                    "clarification_question": (
                        answer
                        if needs_clarification
                        else None
                    ),
                })

            else:
                answer = (
                    "Voici les résultats "
                    "pour votre demande."
                )

                if result.get(
                    "repair_succeeded",
                    False,
                ):
                    explanation = (
                        result.get("repair_explanation")
                        or (
                            "Une correction technique "
                            "a été appliquée au SQL."
                        )
                    )

                    assumptions = []

                # Conserver le SQL réellement exécuté.
                used_proposal["sql"] = result["sql"]

                used_proposal["parameters"] = [
                    {
                        "name": name,
                        "value": value,
                    }
                    for name, value
                    in result["parameters"].items()
                ]

                used_proposal[
                    "clarification_question"
                ] = None

        else:
            raise ValueError(
                "Statut de proposition non reconnu."
            )

        used_proposal["explanation"] = explanation
        used_proposal["assumptions"] = assumptions

        status.update(
            label="Traitement terminé",
            state="complete",
            expanded=False,
        )

    response = {
        "role": "assistant",
        "text": answer,
        "explanation": explanation,
        "assumptions": assumptions,
        "result": result,
        "seconds": time.perf_counter() - started,
    }

    memory = (
        "Proposition utilisée pour cette réponse :\n"
        + json.dumps(
            used_proposal,
            ensure_ascii=False,
        )
        + "\nRéponse affichée :\n"
        + answer
    )

    if result is not None:
        memory += (
            "\nRésultats calculés :\n"
            + json.dumps(
                {
                    "sql": result["sql"],
                    "parameters": result["parameters"],
                    "columns": result["columns"],
                    "rows": result["rows"],
                    "truncated": result["truncated"],
                    "warnings": result["warnings"],
                    "repair_succeeded": result.get(
                        "repair_succeeded",
                        False,
                    ),
                },
                ensure_ascii=False,
            )
        )

    st.session_state.sql_history.extend([
        {
            "role": "user",
            "text": question,
        },
        {
            "role": "model",
            "text": memory,
        },
    ])

    st.session_state.sql_messages.append(
        response
    )

    st.session_state.sql_pending = None
    st.session_state.sql_error = None


initialize_session()


with st.sidebar:
    st.title("Agent SQL")
    st.caption("Base de démonstration : Chinook")

    try:
        coverage = read_json(
            "knowledge/schema.json"
        )["invoice_date_range"]

        st.write(
            "Dates des factures disponibles"
        )

        st.write(
            f"{coverage['min'][:10]} → "
            f"{coverage['max'][:10]}"
        )

    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
    ):
        st.warning(
            "Période disponible non lisible."
        )

    st.caption(
        "Les dates extrêmes ne garantissent "
        "pas la complétude des données."
    )

    if st.button(
        "Nouvelle conversation",
        use_container_width=True,
    ):
        reset_conversation()
        st.rerun()

    st.divider()

    st.write("Exemples de questions")

    st.caption(
        "• Nombre total de factures\n\n"
        "• Les cinq premiers clients "
        "par montant facturé en 2010\n\n"
        "• Montant facturé par mois en 2011"
    )

    st.caption(
        "La conversation n'est pas sauvegardée "
        "durablement. Un rechargement de la page "
        "peut effacer la session."
    )


st.title("Interrogez vos données")

st.write(
    "Posez une question en français. "
    "L’assistant vous demandera "
    "une précision si nécessaire."
)


for message_index, message in enumerate(
    st.session_state.sql_messages
):
    render_message(
        message,
        message_index,
    )


if st.session_state.sql_error:
    st.error(st.session_state.sql_error)


if (
    st.session_state.sql_pending
    and st.session_state.sql_error
):
    st.info(
        "Votre question est conservée : "
        + st.session_state.sql_pending
    )

    retry_column, cancel_column = st.columns(2)

    with retry_column:
        if st.button(
            "Réessayer",
            use_container_width=True,
        ):
            st.session_state.sql_error = None
            st.session_state.sql_run_requested = True
            st.rerun()

    with cancel_column:
        if st.button(
            "Abandonner la question",
            use_container_width=True,
        ):
            st.session_state.sql_messages.append({
                "role": "assistant",
                "text": (
                    "Cette question a été abandonnée."
                ),
            })

            st.session_state.sql_pending = None
            st.session_state.sql_error = None
            st.session_state.sql_run_requested = False
            st.rerun()


question = st.chat_input(
    "Exemple : quel est le montant "
    "total facturé en avril 2010 ?",
    disabled=(
        st.session_state.sql_pending
        is not None
    ),
)


if question and question.strip():
    question = question.strip()

    st.session_state.sql_messages.append({
        "role": "user",
        "text": question,
    })

    st.session_state.sql_pending = question
    st.session_state.sql_error = None
    st.session_state.sql_run_requested = True

    st.rerun()


if (
    st.session_state.sql_run_requested
    and st.session_state.sql_pending is not None
):
    # Changer un réglage graphique ne doit pas
    # relancer Gemini ou le calcul SQL.
    st.session_state.sql_run_requested = False

    try:
        process_question(
            st.session_state.sql_pending
        )

    except errors.APIError as error:
        st.session_state.sql_error = (
            "Le service IA n'a pas répondu "
            "correctement "
            f"(code {error.code}). "
            "Vous pouvez réessayer votre question."
        )

    except SQLValidationError as error:
        st.session_state.sql_error = (
            "La requête proposée a été refusée "
            f"[{error.code}] : {error}"
        )

    except SQLExecutionError as error:
        st.session_state.sql_error = (
            f"Calcul interrompu "
            f"[{error.code}] : {error}"
        )

    except SQLRepairError as error:
        st.session_state.sql_error = (
            f"Traitement interrompu "
            f"[{error.code}] : {error}"
        )

    except FileNotFoundError:
        st.session_state.sql_error = (
            "Un fichier nécessaire est introuvable. "
            "Vérifiez la base dans data "
            "et les fichiers dans knowledge."
        )

    except Exception as error:
        st.session_state.sql_error = (
            "Erreur technique "
            f"({type(error).__name__}). "
            "Vérifiez la configuration du projet."
        )

    st.rerun()