# Agent SQL — Assistant conversationnel pour Chinook

## 1. Problématique

Les employés peuvent avoir besoin de consulter des données commerciales sans connaître SQL, les noms des tables ou les relations entre elles.

Une question comme :

> « Quels sont les cinq clients ayant le montant total facturé le plus élevé en 2011 ? »

nécessite normalement de comprendre le modèle de données, sélectionner les bonnes tables, construire une requête et interpréter les résultats.

Les demandes peuvent également être ambiguës :

> « Quelles sont les ventes en avril ? »

Dans cet exemple, l’année et l’indicateur attendu ne sont pas précisés.

Le projet Agent SQL propose une interface conversationnelle en français pour interroger la base Chinook, avec des contrôles techniques avant l’exécution et une présentation des résultats sous forme de tableaux ou de graphiques.

## 2. Objectifs

Le projet vise à :

- Permettre l’interrogation d’une base de données en langage naturel.
- Générer des requêtes SQL à partir de questions en français.
- Demander une précision lorsque les informations sont insuffisantes.
- Conserver le contexte pour comprendre les questions de suivi.
- Contrôler les requêtes avant leur exécution.
- Corriger certaines erreurs SQL avec une tentative automatique limitée.
- Présenter les résultats avec une visualisation adaptée.
- Rendre le calcul vérifiable en affichant le SQL et ses paramètres.

Le projet est un prototype de démonstration. Les contrôles techniques ne constituent pas une garantie de justesse de l’interprétation métier.

## 3. Fonctionnalités

### 3.1. Questions en langage naturel

L’utilisateur peut poser des questions comme :

- « Combien de factures contient la base sur toute la période ? »
- « Quel est le montant total facturé en avril 2010 ? »
- « Quel est le montant total facturé par pays en 2011 ? »
- « Quels sont les cinq premiers clients par montant facturé en 2010 ? »
- « Quel est le montant total facturé par mois en 2011 ? »

Gemini produit une proposition structurée contenant notamment :

- Le statut de la demande.
- Le SQL proposé.
- Les paramètres.
- Une explication du calcul.
- Les hypothèses retenues.
- Une question de clarification si nécessaire.

Pydantic vérifie le format de cette proposition.

### 3.2. Conversation et clarification

L’assistant peut :

- Demander l’année ou l’indicateur manquant.
- Reconnaître certaines demandes hors périmètre.
- Comprendre une question de suivi comme « Et en 2011 ? ».
- Conserver une question après un échec technique.
- Permettre une nouvelle tentative ou l’abandon de la question.
- Réinitialiser la conversation.

La mémoire est conservée dans la session Streamlit. Aucune sauvegarde durable des conversations n’est implémentée dans cette version.

### 3.3. Exécution SQL contrôlée

Les contrôles comprennent :

- Une seule instruction SQL.
- Une requête de lecture autorisée.
- Le contrôle des tables, colonnes et fonctions accessibles.
- Le refus de `SELECT *`, avec une exception pour `COUNT(*)`.
- La vérification de la correspondance des paramètres.
- La préparation de la requête avec SQLite.
- Une connexion SQLite en lecture seule.
- L’activation de `PRAGMA query_only`.
- Un plafond de 100 lignes retournées.
- Un mécanisme d’interruption des calculs longs, avec un seuil configuré à trois secondes.

Le plafond d’affichage porte sur les lignes retournées. Il ne limite pas les factures prises en compte dans un agrégat comme le montant total facturé.

### 3.4. Classification et correction des erreurs

Les erreurs possèdent deux informations :

- `code` : catégorie de l’erreur.
- `repairable` : possibilité d’envisager une correction SQL.

Certaines erreurs peuvent déclencher une correction :

- Colonne inexistante.
- Table inexistante.
- Colonne ambiguë.
- Certaines erreurs de syntaxe.
- Incohérence entre paramètres attendus et fournis.

La correction respecte le déroulement suivant :

1. Détection d’une erreur autorisée à la correction.
2. Envoi de la question, du SQL et de l’erreur à Gemini.
3. Production d’une seule proposition de correction.
4. Nouvelle validation complète.
5. Exécution uniquement si les contrôles réussissent.

Les paramètres d’origine sont réutilisés à l’identique.

Les refus de sécurité ne déclenchent pas de correction. Si la correction échoue, le traitement s’arrête.

La limite est d’une correction automatique par traitement. Le bouton « Réessayer » lance un nouveau traitement de la question.

### 3.5. Contrôle temporel

L’assistant tient compte de la période disponible dans la base :

- Une période entièrement extérieure peut être refusée.
- Une période partiellement couverte déclenche un avertissement.
- Une absence de données ne doit pas être présentée automatiquement comme un montant nul.

Le contrôle temporel accepte un périmètre défini de filtres SQL. Certaines expressions temporelles complexes restent hors périmètre.

### 3.6. Tableaux et graphiques

Chaque résultat dispose de deux onglets :

- **Tableau** : données calculées.
- **Graphique** : représentation adaptée au résultat.

| Résultat | Représentation proposée |
|---|---|
| Une valeur numérique | Carte d’indicateur |
| Classement de clients ou de catégories | Barres horizontales |
| Évolution par mois ou année | Courbe chronologique |
| Plusieurs indicateurs numériques | Choix de l’indicateur à représenter |

L’utilisateur peut modifier les réglages compatibles avec les données.

Le module de visualisation :

- Repère les identifiants pour éviter de les traiter comme des mesures.
- Peut assembler les prénoms et noms des clients.
- Préserve les valeurs issues du SQL, sans ajouter de nouvelle somme.
- Ne transforme pas les valeurs manquantes en zéros.
- Désactive le graphique lorsque le résultat est tronqué.
- Limite les barres à 30 catégories pour conserver un affichage lisible.
- Conserve le tableau lorsqu’une représentation graphique n’est pas adaptée.

Changer le graphique ou son tri ne relance ni Gemini ni le calcul SQL.

### 3.7. Transparence et limites actuelles

L’interface affiche :

- Le SQL exécuté.
- Les paramètres.
- Les avertissements.
- Le temps de traitement.
- Le temps SQLite.
- Le SQL initial refusé lorsqu’une correction a réussi.

Les montants sont présentés sans symbole monétaire, la devise n’étant pas confirmée dans le contexte métier.

Les principales limites sont :

- Une interprétation incorrecte peut produire un SQL techniquement valide.
- La disponibilité dépend du modèle Gemini et de son API.
- Les données Chinook ne couvrent pas les périodes récentes.
- Les marges, stocks et encaissements ne sont pas disponibles dans les données utilisées.
- Les conversations et les journaux d’exécution ne sont pas sauvegardés durablement.
- L’authentification et les permissions par employé ne sont pas implémentées.

L’API HTTP et l’automatisation avec n8n sont prévues pour une évolution ultérieure.

## 4. Architecture

### 4.1. Organisation du traitement

Le projet utilise un workflow agentique contrôlé, orchestré en Python.

Gemini assure deux tâches :

1. Générer une proposition SQL.
2. Proposer une correction technique lorsqu’elle est autorisée.

Python contrôle les transitions, la validation et l’exécution.

```mermaid
flowchart TD
    U["Question et historique"] --> G["Gemini : proposition SQL"]
    K["Schéma et règles métier"] --> G

    G -->|"Demande prête"| P["Python : contrôles et exécution SQLite"]
    G -->|"Clarification ou hors périmètre"| A["Réponse dans Streamlit"]

    P -->|"Résultats"| A
    P -->|"Erreur corrigible : une seule fois"| R["Gemini : correction SQL"]

    R -->|"SQL corrigé à revalider"| P
    R -->|"Précision nécessaire"| A

    P -->|"Refus ou échec final"| E["Traitement interrompu"]
    R -->|"Échec technique"| E
```

Gemini n’accède pas directement à la base. SQLite réalise les calculs après les contrôles Python.

Le modèle reçoit le schéma, les règles métier, la question et l’historique des échanges terminés. Cet historique peut contenir des résultats précédemment affichés.

### 4.2. Principaux fichiers

| Fichier ou dossier | Rôle |
|---|---|
| `app.py` | Interface Streamlit et gestion de la conversation |
| `generate_sql.py` | Génération de propositions SQL avec Gemini |
| `validate_sql.py` | Validation technique et classification des erreurs |
| `date_guard.py` | Contrôle des périodes demandées |
| `execute_generated.py` | Exécution SQLite contrôlée |
| `repair_sql.py` | Proposition de correction avec Gemini |
| `execute_with_repair.py` | Exécution avec une correction éventuelle |
| `charts.py` | Analyse des résultats et visualisations |
| `knowledge/schema.json` | Description du schéma et période disponible |
| `knowledge/business_context.json` | Définitions et règles métier |
| `data/Chinook_Sqlite.sqlite` | Base de démonstration |
| `evaluation/` | Références et tests de calcul |
| `export_schema.py` | Export du schéma de la base |
| `inspect_db.py` | Inspection des tables et relations |
| `test_llm.py` | Vérification de l’accès au modèle |

Les scripts du parcours initial, notamment `interpret_question.py`, `run_question.py` et les anciennes interfaces de conversation, correspondent à des étapes antérieures du projet.

Les points d’entrée de référence pour cette version sont `app.py` et `execute_with_repair.py`.

## 5. Technologies

| Technologie | Utilisation |
|---|---|
| Python | Logique applicative et orchestration |
| Gemini API | Génération et correction du SQL |
| Google Gen AI SDK | Communication avec Gemini |
| Pydantic | Validation des données structurées |
| SQLite et `sqlite3` | Stockage et calcul des résultats |
| SQLGlot | Analyse de la structure SQL |
| Streamlit | Interface conversationnelle |
| Pandas | Manipulation et affichage des résultats |
| Altair | Graphiques |
| python-dotenv | Lecture de la configuration |
| HTTPX | Gestion de certaines erreurs réseau |

Le développement a été réalisé avec Python 3.13.

### Données utilisées

Le projet utilise [Chinook](https://github.com/lerocha/chinook-database), une base exemple représentant un magasin de médias numériques.

La version utilisée dans ce projet contient :

| Élément | Valeur |
|---|---:|
| Tables | 11 |
| Clients | 59 |
| Factures | 412 |
| Lignes de facture | 2 240 |
| Titres | 3 503 |

Les dates des factures vont du **1er janvier 2009 au 22 décembre 2013**.

Les données proviennent du projet de Luis Rocha. Consulter la [licence Chinook](https://github.com/lerocha/chinook-database/blob/master/LICENSE.md) et conserver les mentions requises lors de leur redistribution.

## 6. Installation

Les commandes suivantes sont prévues pour Windows PowerShell.

### 6.1. Prérequis

- Python installé.
- Git installé.
- Une connexion Internet.
- Une clé Gemini API.
- Un modèle Gemini accessible avec le compte utilisé.

SQLite est accessible depuis Python avec le module standard `sqlite3`. Aucun serveur de base de données supplémentaire n’est nécessaire pour cette version.

### 6.2. Récupérer le projet

```powershell
git clone https://github.com/AYOUB10mnsr/Agent_SQL.git
cd Agent_SQL
```

### 6.3. Créer l’environnement Python

```powershell
python -m venv .venv
```

Installer les dépendances :

```powershell
.\.venv\Scripts\python.exe -m pip install google-genai python-dotenv pydantic sqlglot streamlit pandas altair httpx
```

Les commandes utilisent directement Python depuis `.venv`. L’activation de l’environnement n’est donc pas obligatoire.

Cette commande installe des versions non figées des bibliothèques. Une reproduction stricte nécessite de consigner les versions d’un environnement validé.

### 6.4. Préparer la base

Le fichier SQLite doit être présent ici :

```text
data/Chinook_Sqlite.sqlite
```

Si les données sont fournies dans une archive ZIP, décompresser l’archive avant de lancer l’application.

Les données originales sont disponibles dans les [versions officielles de Chinook](https://github.com/lerocha/chinook-database/releases).

Utiliser une version compatible avec les statistiques et la période décrites précédemment. Les références de test dépendent de la version des données.

### 6.5. Configurer Gemini

Créer un fichier `.env` à la racine :

```dotenv
GEMINI_API_KEY=VOTRE_CLE_API
GEMINI_MODEL=NOM_DU_MODELE_ACCESSIBLE_AVEC_VOTRE_COMPTE
```

Créer une clé depuis [Google AI Studio](https://aistudio.google.com/apikey).

Remplacer les valeurs d’exemple par la configuration réelle.

Le fichier `.env` doit rester exclu de Git.

### 6.6. Vérifier les données et le modèle

Inspecter la base :

```powershell
.\.venv\Scripts\python.exe .\inspect_db.py
```

Exporter ou actualiser le schéma :

```powershell
.\.venv\Scripts\python.exe .\export_schema.py
```

Tester l’accès au modèle :

```powershell
.\.venv\Scripts\python.exe .\test_llm.py
```

## 7. Exécution du projet

### 7.1. Lancer l’interface

```powershell
.\.venv\Scripts\python.exe -m streamlit run .\app.py
```

Ouvrir l’adresse locale affichée dans le terminal.

Le terminal reste occupé pendant le fonctionnement du serveur. Utiliser un deuxième terminal pour les autres commandes.

### 7.2. Utiliser la conversation

Exemple de question :

```text
Quels sont les cinq clients ayant le montant total facturé le plus élevé en 2010 ?
```

Puis poser une question de suivi :

```text
Et en 2011 ?
```

L’assistant doit reprendre le classement demandé et modifier la période.

Après une réponse :

- Consulter les résultats dans l’onglet **Tableau**.
- Ouvrir l’onglet **Graphique** pour la visualisation.
- Déplier **Voir le calcul et la requête SQL** pour examiner le SQL et les paramètres.

### 7.3. Commandes de l’interface

| Action | Fonction |
|---|---|
| Nouvelle conversation | Effacer les échanges et le contexte de session |
| Réessayer | Relancer le traitement de la question conservée après un échec |
| Abandonner la question | Libérer la saisie sans poursuivre cette demande |

Une clarification permet de répondre directement à l’assistant pour compléter la demande.

### 7.4. Utiliser le parcours terminal

Pour traiter une question avec une correction SQL éventuelle :

```powershell
.\.venv\Scripts\python.exe .\execute_with_repair.py
```

Pour afficher uniquement une proposition SQL :

```powershell
.\.venv\Scripts\python.exe .\generate_sql.py
```

Pour utiliser la génération, la validation et l’exécution contrôlée sans la couche de correction :

```powershell
.\.venv\Scripts\python.exe .\execute_generated.py
```

### 7.5. Vérifier les calculs et les contrôles

Exécuter les tests de calcul du parcours initial :

```powershell
.\.venv\Scripts\python.exe .\evaluation\test_queries.py
```

Résultat obtenu sur la base utilisée :

```text
Bilan : 4/4 tests réussis.
```

Ces quatre cas couvrent :

1. Le nombre total de factures.
2. Le montant total facturé.
3. La quantité totale vendue.
4. Les montants facturés par mois.

Exécuter les contrôles du validateur :

```powershell
.\.venv\Scripts\python.exe .\validate_sql.py --self-test
```

Résultat obtenu :

```text
Bilan : 11/11 tests réussis.
```

Ces tests n’appellent pas Gemini. Ils ne mesurent pas la qualité de compréhension des questions.

Une évaluation du parcours complet nécessite également des questions de référence, des réponses attendues et des scénarios conversationnels.

### 7.6. Quelques résultats de vérification

| Demande | Résultat attendu sur la base utilisée |
|---|---:|
| Nombre total de factures | 412 |
| Montant total facturé sur toute la période | 2 328,60 |
| Montant total facturé en 2010 | 481,45 |
| Montant total facturé en avril 2010 | 37,62 |

Les montants sont exprimés en unités monétaires, sans devise supposée.

Le fait d’obtenir ces résultats valide ces cas précis ; cela ne démontre pas l’exactitude de toutes les questions possibles.
