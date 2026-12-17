import math
import re
import unicodedata

import altair as alt
import pandas as pd
import sqlglot
import streamlit as st
from sqlglot import exp


def normalize_name(name):
    text = unicodedata.normalize("NFKD", str(name))
    text = "".join(
        character
        for character in text
        if not unicodedata.combining(character)
    )

    return re.sub(
        r"[^a-z0-9]",
        "",
        text.lower(),
    )


def is_identifier(name):
    text = str(name)

    known = {
        "id",
        "customerid",
        "employeeid",
        "invoiceid",
        "invoicelineid",
        "trackid",
        "albumid",
        "artistid",
        "genreid",
        "mediatypeid",
        "playlistid",
        "supportrepid",
        "idclient",
        "idfacture",
    }

    return (
        normalize_name(text) in known
        or bool(
            re.search(
                r"(^|[ _])id($|[ _])",
                text,
                re.I,
            )
        )
        or text.endswith(("Id", "ID"))
        or normalize_name(text).startswith("identifiant")
    )


def sql_roles(sql, columns):
    """
    Repère certains identifiants et agrégats à partir
    du SQL déjà exécuté. Aucune requête n'est exécutée ici.
    """
    identifiers = set()
    aggregates = set()

    try:
        tree = sqlglot.parse_one(
            sql or "",
            read="sqlite",
        )

        if (
            not isinstance(tree, exp.Select)
            or len(tree.expressions) != len(columns)
        ):
            return identifiers, aggregates

        for name, expression in zip(
            columns,
            tree.expressions,
        ):
            if expression.find(exp.AggFunc) is not None:
                aggregates.add(name)

            else:
                references = list(
                    expression.find_all(exp.Column)
                )

                if references and all(
                    is_identifier(column.name)
                    for column in references
                ):
                    identifiers.add(name)

    except (
        sqlglot.errors.SqlglotError,
        RecursionError,
    ):
        pass

    return identifiers, aggregates


def date_column(series, name):
    """
    Reconnaît les dates ISO, les mois YYYY-MM
    et les années explicitement nommées.
    """
    values = series.dropna()

    if values.empty:
        return None

    text = values.astype(str)
    key = normalize_name(name)

    grain = "day"
    date_format = None

    if (
        key in {"an", "annee", "year"}
        or "annee" in key
        or "year" in key
    ):
        years = pd.to_numeric(
            values,
            errors="coerce",
        )

        if (
            years.notna().all()
            and years.between(1000, 9999).all()
            and (years % 1 == 0).all()
        ):
            text = years.astype("int64").astype(str)
            date_format = "%Y"
            grain = "year"

    if date_format is None:
        if text.str.fullmatch(
            r"\d{4}-\d{2}"
        ).all():
            date_format = "%Y-%m"
            grain = "month"

        elif not text.str.fullmatch(
            r"\d{4}-\d{2}-\d{2}([ T].*)?"
        ).all():
            return None

    parsed = pd.to_datetime(
        text,
        format=date_format,
        errors="coerce",
    )

    if parsed.isna().any():
        return None

    return parsed.reindex(series.index), grain


def analyse_result(dataframe, sql=""):
    identifiers, aggregates = sql_roles(
        sql,
        list(dataframe.columns),
    )

    measures = {}
    dates = {}
    dimensions = {}

    for name in dataframe.columns:
        series = dataframe[name]

        identifier = (
            name in identifiers
            or (
                is_identifier(name)
                and name not in aggregates
            )
        )

        temporal = (
            None
            if identifier
            else date_column(series, name)
        )

        if temporal is not None:
            dates[name] = temporal

        numeric = pd.to_numeric(
            series,
            errors="coerce",
        )

        values = numeric.dropna()

        temporal_name = any(
            word in normalize_name(name)
            for word in (
                "date",
                "mois",
                "month",
                "annee",
                "year",
            )
        )

        is_measure = (
            not identifier
            and temporal is None
            and (
                not temporal_name
                or name in aggregates
            )
            and not pd.api.types.is_bool_dtype(numeric)
            and not values.empty
            and numeric.notna().sum() == series.notna().sum()
            and values.map(
                lambda value: math.isfinite(float(value))
            ).all()
        )

        if is_measure:
            measures[name] = numeric

        else:
            dimensions[name] = series.astype("string")

    # Proposer un nom complet pour les résultats par client.
    names = {
        normalize_name(name): name
        for name in dataframe.columns
    }

    first = (
        names.get("firstname")
        or names.get("prenom")
    )

    last = (
        names.get("lastname")
        or names.get("nom")
    )

    if first and last and first != last:
        label = (
            dataframe[first].fillna("").astype(str)
            + " "
            + dataframe[last].fillna("").astype(str)
        ).str.strip().replace("", pd.NA)

        customer_id = (
            names.get("customerid")
            or names.get("idclient")
        )

        # Distinguer les personnes ayant le même nom.
        if (
            label.dropna().duplicated().any()
            and customer_id
        ):
            label = (
                label
                + " (#"
                + dataframe[customer_id].astype("string")
                + ")"
            )

        dimensions = {
            "Prénom + nom": label,
            **dimensions,
        }

    return measures, dates, dimensions


def pretty_name(name):
    return re.sub(
        r"(?<=[a-z])(?=[A-Z])",
        " ",
        str(name),
    ).replace("_", " ")


def decimal_places(name, values):
    monetary = any(
        word in normalize_name(name)
        for word in (
            "montant",
            "price",
            "prix",
            "panier",
            "revenue",
            "totalfacture",
        )
    )

    has_decimals = (
        values.dropna() % 1 != 0
    ).any()

    return 2 if monetary or has_decimals else 0


def build_chart(
    labels,
    values,
    measure,
    dimension,
    *,
    dates=None,
    grain=None,
    order="SQL",
):
    decimals = decimal_places(measure, values)

    # Les champs internes évitent les problèmes avec
    # les alias SQL contenant des points ou parenthèses.
    plot = pd.DataFrame({
        "_label": labels,
        "_value": values,
    })

    plot = plot.dropna(subset=["_label"])

    if dates is None:
        plot = plot.dropna(subset=["_value"])

        if order != "SQL":
            plot = plot.sort_values(
                "_value",
                ascending=order == "Croissant",
                kind="mergesort",
            )

        return (
            alt.Chart(plot)
            .mark_bar()
            .encode(
                x=alt.X(
                    "_value:Q",
                    title=pretty_name(measure),
                    scale=alt.Scale(zero=True),
                ),
                y=alt.Y(
                    "_label:N",
                    title=pretty_name(dimension),
                    sort=plot["_label"].tolist(),
                ),
                tooltip=[
                    alt.Tooltip(
                        "_label:N",
                        title=pretty_name(dimension),
                    ),
                    alt.Tooltip(
                        "_value:Q",
                        title=pretty_name(measure),
                        format=f",.{decimals}f",
                    ),
                ],
            )
            .properties(
                height=max(
                    220,
                    min(750, len(plot) * 28),
                )
            )
        )

    plot["_date"] = dates.reindex(plot.index)

    plot = (
        plot.dropna(subset=["_date"])
        .sort_values("_date")
    )

    # Couper la courbe autour des valeurs absentes.
    breaks = (
        plot["_value"].isna()
        | plot["_value"].shift().isna()
    )

    # Couper aussi les interruptions de mois ou d'années,
    # sans inventer de lignes ou de valeurs à zéro.
    if grain in {"month", "year"}:
        serial = plot["_date"].dt.year

        if grain == "month":
            serial = (
                serial * 12
                + plot["_date"].dt.month
            )

        breaks = breaks | serial.diff().gt(1)

    plot["_segment"] = breaks.cumsum()
    plot = plot.dropna(subset=["_value"])

    return (
        alt.Chart(plot)
        .mark_line(point=True)
        .encode(
            x=alt.X(
                "_date:T",
                title=pretty_name(dimension),
            ),
            y=alt.Y(
                "_value:Q",
                title=pretty_name(measure),
                scale=alt.Scale(zero=True),
            ),
            detail=alt.Detail("_segment:N"),
            tooltip=[
                alt.Tooltip(
                    "_label:N",
                    title=pretty_name(dimension),
                ),
                alt.Tooltip(
                    "_value:Q",
                    title=pretty_name(measure),
                    format=f",.{decimals}f",
                ),
            ],
        )
        .properties(height=340)
    )


def render_result_chart(dataframe, result, *, key):
    if (
        dataframe.empty
        or dataframe.isna().all().all()
    ):
        st.info(
            "Aucune donnée calculable à représenter."
        )
        return

    if not dataframe.columns.is_unique:
        st.info(
            "Les colonnes portent des noms identiques. "
            "Utilisez des alias SQL distincts."
        )
        return

    if result.get("truncated", False):
        st.warning(
            "Résultat tronqué : graphique désactivé "
            "pour éviter une vue incomplète. "
            "Demandez un regroupement "
            "ou un classement plus court."
        )
        return

    measures, dates, dimensions = analyse_result(
        dataframe,
        result.get("sql", ""),
    )

    if not measures:
        st.info(
            "Aucun indicateur numérique identifié. "
            "Le tableau reste disponible."
        )
        return

    if len(measures) > 1:
        measure = st.selectbox(
            "Indicateur à représenter",
            list(measures),
            index=None,
            placeholder="Choisissez un indicateur",
            key=f"{key}_measure",
        )

        if measure is None:
            st.info(
                "Choisissez un seul indicateur "
                "pour conserver une unité cohérente."
            )
            return

    else:
        measure = next(iter(measures))

    values = measures[measure]
    dimension = None

    if dimensions:
        preferred = [
            name
            for name in dates
            if dates[name][0].dropna().is_unique
        ]

        preferred += [
            name
            for name, labels in dimensions.items()
            if (
                not is_identifier(name)
                and labels.is_unique
            )
        ]

        options = list(dimensions)
        default = (
            preferred[0]
            if preferred
            else options[0]
        )

        if len(options) > 1:
            dimension = st.selectbox(
                "Libellé ou période",
                options,
                index=options.index(default),
                key=f"{key}_dimension",
            )

        else:
            dimension = default

    if (
        len(dataframe) > 1
        and dimension is None
    ):
        st.info(
            "Une catégorie ou une période est nécessaire "
            "pour construire ce graphique."
        )
        return

    if dimension is not None:
        labels = dimensions[dimension]

        if labels.dropna().duplicated().any():
            st.info(
                "Plusieurs lignes partagent ce libellé. "
                "Choisissez un libellé unique ou demandez "
                "un regroupement SQL. "
                "Aucune somme n'est ajoutée ici."
            )
            return

    else:
        labels = pd.Series(
            "Résultat",
            index=dataframe.index,
        )

    valid = labels.notna() & values.notna()

    if not valid.any():
        st.info(
            "Aucune valeur représentable pour ce choix."
        )
        return

    if not valid.all():
        st.warning(
            f"{int((~valid).sum())} ligne(s) "
            "avec une valeur ou un libellé absent. "
            "Elles restent dans le tableau "
            "et ne deviennent pas zéro."
        )

    choices = []

    if len(dataframe) == 1:
        choices.append("Indicateur")

    if dimension is not None:
        choices.append("Barres horizontales")

    if (
        dimension in dates
        and dates[dimension][0].dropna().is_unique
        and int(valid.sum()) >= 2
    ):
        choices.append("Courbe")

    automatic = (
        "Indicateur"
        if len(dataframe) == 1
        else "Courbe"
        if "Courbe" in choices
        else "Barres horizontales"
    )

    if len(choices) > 1:
        choice = st.selectbox(
            "Représentation",
            ["Automatique", *choices],
            key=f"{key}_type",
        )

    else:
        choice = "Automatique"

    if choice == "Automatique":
        choice = automatic

    if choice == "Indicateur":
        decimals = decimal_places(
            measure,
            values,
        )

        text = (
            f"{values.iloc[0]:,.{decimals}f}"
            .replace(",", " ")
            .replace(".", ",")
        )

        st.metric(
            pretty_name(measure),
            text,
        )

        if dimension is not None:
            st.caption(
                f"{pretty_name(dimension)} : "
                f"{labels.iloc[0]}"
            )

        return

    if choice == "Barres horizontales":
        if int(valid.sum()) > 30:
            st.info(
                "Plus de 30 catégories : demandez "
                "un classement plus court "
                "pour un graphique lisible."
            )
            return

        order = st.selectbox(
            "Ordre d'affichage",
            ["SQL", "Décroissant", "Croissant"],
            key=f"{key}_order",
        )

        chart = build_chart(
            labels,
            values,
            measure,
            dimension,
            order=order,
        )

    else:
        parsed, grain = dates[dimension]

        chart = build_chart(
            labels,
            values,
            measure,
            dimension,
            dates=parsed,
            grain=grain,
        )

        st.caption(
            "Périodes absentes et valeurs manquantes "
            "ne sont pas remplacées par zéro."
        )

    st.altair_chart(
        chart,
        use_container_width=True,
    )

    st.caption(
        f"Graphique basé sur les {len(dataframe)} "
        "ligne(s) retournée(s). "
        "Les valeurs ne sont pas réagrégées "
        "et aucune devise n'est supposée."
    )