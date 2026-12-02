# Planning CESI → Google Agenda (via URL)

Génère automatiquement un fichier `planning.ics` à partir de ton emploi du temps
ENT CESI, publié à une URL publique par **GitHub Actions + GitHub Pages**.
Tu t'abonnes ensuite à cette URL depuis **Google Agenda** : plus besoin de rien
faire, le calendrier se met à jour tout seul.

---

## 1. Créer le dépôt

1. Crée un nouveau dépôt sur GitHub (par ex. `cesi-planning`).
2. Dépose ces fichiers à la racine :
   - `planning_ics.py`
   - `requirements.txt`
   - `index.html`
   - `.gitignore`
   - `.github/workflows/planning.yml`

> ⚠️ Le `planning.ics` produit sera **accessible publiquement** (c'est obligatoire
> pour que Google Agenda puisse le lire). Il contient ton emploi du temps mais
> **jamais** tes identifiants. Si tu préfères, mets un nom de fichier difficile à
> deviner (voir §6).

## 2. Mettre tes identifiants dans les *Secrets*

Dans le dépôt : **Settings → Secrets and variables → Actions → New repository secret**.
Ajoute :

| Nom                 | Valeur                                   |
|---------------------|------------------------------------------|
| `ENT_EMAIL`         | ton e-mail CESI                          |
| `ENT_PASSWORD`      | ton mot de passe ENT                     |
| `ENT_CODE_PERSONNE` | ton code personne (optionnel, défaut : `2563611`) |

Les secrets sont chiffrés et ne s'affichent jamais dans les logs.

## 3. Activer GitHub Pages

**Settings → Pages → Build and deployment → Source : GitHub Actions.**

## 4. Lancer une première fois

Onglet **Actions → « Planning CESI -> ICS » → Run workflow**.
À la fin, l'étape *deploy* affiche l'URL du site, du type :

```
https://TON-PSEUDO.github.io/cesi-planning/
```

Ton fichier est donc à :

```
https://TON-PSEUDO.github.io/cesi-planning/planning.ics
```

Ouvre la page d'accueil : elle affiche directement la bonne URL à copier.

## 5. S'abonner dans Google Agenda

1. Sur ordinateur, ouvre [Google Agenda](https://calendar.google.com).
2. À gauche, à côté de **« Autres agendas »**, clique sur **＋ → À partir de l'URL**.
3. Colle l'URL `…/planning.ics` et valide.

> ⏱️ Google rafraîchit les agendas par URL **assez lentement** (souvent entre
> quelques heures et 24 h). C'est une limite de Google, pas du script.

## 6. Options utiles

- **Fréquence de mise à jour** : modifie la ligne `cron` dans
  `.github/workflows/planning.yml` (en heures **UTC**).
- **Combien de semaines** : variables d'env `ENT_WEEKS_AHEAD` (défaut 8) et
  `ENT_WEEKS_BACK` (défaut 1), ou les options `--weeks-ahead` / `--weeks-back`.
- **Nom de fichier secret** : lance avec `--out public/mon-planning-xyz123.ics`
  (adapte aussi `index.html` si besoin) pour une URL non devinable.
- **Nom du calendrier** : secret/variable `ENT_CAL_NAME`.

## 7. Bon à savoir

- Les workflows planifiés sont **désactivés après 60 jours sans activité** sur le
  dépôt. Un `git push` de temps en temps, ou un *Run workflow* manuel, les
  réactive.
- Si la connexion échoue (`Connexion refusée…`), vérifie tes secrets. Si le CESI
  active une double authentification, la connexion automatique ne sera plus
  possible.

## Lancer en local (test)

```bash
pip install -r requirements.txt
export ENT_EMAIL="prenom.nom@viacesi.fr"
export ENT_PASSWORD="…"
python planning_ics.py --out public/planning.ics
```
