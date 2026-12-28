# Plan du rapport (10 pages max)

0. Page de garde : noms des étudiants, nom du projet, lien du repo GitHub (obligatoire)
1. Problème et intérêt métier (0,5 p) : préparer un appel d'offres agroalimentaire, risques (fournisseur non conforme, certification expirée, envoi sans validation)
2. Architecture (1,5 p) : schéma (docs/ARCHITECTURE.md), registres d'outils et de skills, context builder, état SQLite, guardrails
3. Workflow (1 p) : nœuds, conditions, clarification, validation humaine, limites d'exécution
4. Données (0,5 p) : catalogue fictif, construction des scénarios, split dev/test
5. Choix de modèles et d'outils (0,5 p) : Ollama qwen3:4b-instruct (la variante thinking de qwen3:4b écartée, voir artifacts/results/model_selection), pourquoi le modèle n'extrait et ne rédige que ce que les outils ne calculent pas
6. Expériences (1 p) : harness contre baseline à un prompt, protocole, métriques
7. Résultats (1,5 p) : tableau par système et par catégorie, coût et latence
8. Analyse d'échec (1 p) : un cas tracé de bout en bout, cause, correction proposée
9. Limites et améliorations (0,5 p)
10. Contributions et usage des outils d'IA (0,5 p)
