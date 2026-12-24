# VideoLibraryOptimizer

![License: AGPL v3](https://img.shields.io/badge/License-AGPL_v3-blue.svg)
![Python](https://img.shields.io/badge/python-3.11%2B-blue.svg)

[English](README.md) · **Français**

Scanne une bibliothèque vidéo (films + séries), repère les fichiers **trop lourds
pour leur résolution/durée**, les classe par priorité de réencodage, et permet de
les réencoder en **léger mais qualitatif** (4K/HD *light*) en toute sécurité.

- **Résolution conservée**, **toutes les pistes audio conservées** (copie
  bit-perfect, **jamais** de ré-encodage audio), **tous les sous-titres
  conservés**, chapitres/métadonnées préservés, sortie **MKV**.
- Codec au choix : **HEVC x265** ou **SVT-AV1**, en **10-bit** (défaut) ou **8-bit**
  (meilleure compatibilité de lecture), réglable **par job**.
- Profils de qualité **CRF** prédéfinis, classés **du plus qualitatif au plus
  compressé** : **Archive → Light → Balanced → Compact → Mini → Extreme** (tous
  modifiables).
- **Carte de la bibliothèque** façon *WinDirStat* : treemap où l'aire = la taille du
  fichier et la couleur = le score de priorité, avec aperçu du gain estimé.
- **Détection animation/anime** (TMDB + repli mots-clés) avec cible bits/pixel
  dédiée — un anime est jugé « bien encodé » selon des critères d'animation.
- Sélection explicite de films, de **saisons entières** ou d'**épisodes à l'unité**.
- **Encodages en parallèle** (réglable) pour exploiter les CPU multi-cœurs.
- Workflow sûr : le fichier (souvent sur NAS) est **copié en local**, réencodé,
  **validé** (durée, pistes, lisibilité, gain), puis — après **confirmation
  manuelle** — remis dans son dossier d'origine (remplacement atomique).
- **Suivi des fichiers déjà traités** : un fichier réencodé n'est plus reproposé
  et le **gain de place total cumulé** est affiché dans la barre de menu.

- **Mode simple** : tu choisis **qualité ou espace gagné** et un **temps**
  (« cette nuit · 8 h ») ; l'app prend elle-même les fichiers qui libèrent le
  plus de place par heure d'encodage.
- **Automatisation** : plage horaire, pause quand le PC est utilisé, validation
  automatique, notifications, et Plex / Jellyfin / Sonarr / Radarr prévenus après
  chaque remplacement.
- Interface en **français et en anglais**.

> Interface web locale, mono-utilisateur, pensée pour tourner sur la machine qui
> encode. Fonctionne sous **Windows** et **Linux** (testé sur Ryzen 9 9950X3D).

## Fonctionnalités

- **Scan récursif** d'un chemin (NAS : chemin UNC `\\serveur\partage` sous Windows,
  dossier monté — SMB/NFS — sous Linux),
  avec cache (un fichier inchangé n'est pas ré-analysé). **Plusieurs dossiers en
  parallèle** (une carte de progression par scan), **analyse ffprobe multi-thread**
  (nombre de workers réglable — utile sur NAS), et **nettoyage du cache limité au
  dossier scanné** (scanner un dossier ne vide plus le cache des autres).
- **Carte de la bibliothèque** (*WinDirStat*) : treemap imbriquée par dossiers, un
  pavé par fichier (**aire = taille**, **couleur = score**, **gain estimé** dessiné
  dans le pavé) ; **zoom** molette + **drill-down** par dossier, **panneau de
  détails** repliable, et **filtres** cochables par **scan** et par **catégorie**
  (candidat / déjà efficace / exclu / réencodé).
- **Score de priorité composite** : surdébit (bits/pixel réel vs cible par
  résolution **et par type de contenu**) + gain d'espace estimé, recalculé à la
  volée selon le codec/profil choisi. Le cache d'un fichier est **rafraîchi**
  après traitement (re-probe + re-score) pour refléter le nouveau débit.
- **Mode simple** (bouton sur les pages Scan, Films et Séries) : un objectif —
  **Qualité** (profil Light) ou **Espace gagné** (profil Compact) — et un temps
  d'encodage, réglé avec un curseur qui va jusqu'à 3 jours et montre les jours, les nuits et l'heure de fin. L'app choisit films et épisodes
  par **rendement** décroissant (gain estimé ÷ temps d'encodage estimé) jusqu'à
  remplir ce temps, file en cours comprise, et affiche le total avant d'ajouter.
- **Films** : table triable (rendement / gain / surdébit / taille / temps),
  responsive, multi-sélection, gain affiché en barre.
- **Séries** : liste triée par rendement ; détail par saison avec sélection
  d'épisodes à l'unité, « tout cocher » par saison, et **« Sélectionner les
  candidats »** en un clic.
- **Type de contenu** : badge **Film / Animation / Anime** par fichier,
  corrigeable d'un clic (verrouillé contre le re-scan).
- **Encodages parallèles** : plusieurs jobs simultanés (nombre réglable), chacun
  annulable, **mis en pause / repris** individuellement ; **préchargement** des
  fichiers suivants en local pendant que l'encodage en cours tourne.
- **File d'attente** : progression temps réel (WebSocket), **validation manuelle
  non bloquante** avant remplacement — avec **« Tout valider »** et **validation par
  saison** —, **épisodes regroupés par série/saison sous un en-tête repliable**,
  **pause / reprise / arrêt globaux**, nettoyage (global + par job), reprise après
  crash.
- **Automatisation** (Réglages) :
  - **plage horaire** : la file n'encode qu'entre deux heures (ex. 23:00 → 07:00) ;
  - **pause quand le PC est utilisé** : les encodages sont figés dès que d'autres
    programmes chargent le processeur ou la carte graphique (jeu, montage…), puis
    reprennent seuls ; sensibilité réglable. La charge de la carte graphique est
    lue sous Linux (AMD, NVIDIA) et sous Windows avec une carte NVIDIA ; ailleurs
    seule la charge du processeur compte ;
  - **validation automatique** : un encodage réussi remplace l'original sans
    attendre (seulement avec une corbeille : l'original reste récupérable) ;
  - « **Lancer maintenant** » passe outre la plage horaire ou la pause jusqu'à
    l'arrêt de la file.
- **Plex, Jellyfin/Emby, Sonarr, Radarr** : après un remplacement ils sont
  prévenus pour relire le fichier (nouvelle taille, nouveau codec, nouveau nom).
  Aucune correspondance de chemins à régler : un dossier de bibliothèque est
  reconnu par son nom, même monté ailleurs (NAS, conteneur). Les remplacements
  d'une même saison sont regroupés en un seul rafraîchissement.
- **Notifications** ntfy, Discord, Telegram : fin de file (fichiers encodés,
  place gagnée, échecs, à valider) et échec d'un encodage. Bouton « Tester »
  pour chaque service.
- **Déjà traité** : les fichiers réencodés par l'app sont marqués, exclus des
  candidats et regroupés à part ; **compteur de gain total** dans la barre de menu.
- **Nom de sortie** : tag optionnel ajouté au nom de fichier et réécriture
  optionnelle des tokens de codec (x264→x265…). Métadonnées de débit vidéo
  corrigées automatiquement à chaque encode.
- **Remplacement sans risque** : la version réencodée est d'abord copiée à côté
  de l'original puis **relue et comparée octet par octet** (empreinte BLAKE2) ;
  l'app vérifie que **l'original n'a pas changé depuis l'encodage** (ex. remplacé
  par Radarr/Sonarr) ; l'original part ensuite dans une **corbeille**
  (`.vlo-corbeille` à la racine du dossier scanné, 14 jours par défaut) et peut
  être **remis en place** d'un clic depuis la file. Un arrêt brutal pendant un
  remplacement est réparé au démarrage suivant.
- **Accès protégé** : depuis un autre appareil (téléphone…), un mot de passe est
  demandé ; le PC lui-même n'en a pas besoin.
- **Démarrage automatique** avec le PC et **relance automatique** si le serveur
  plante ou ne répond plus (superviseur intégré, Windows et Linux).
- **Logs** intégrés (avec stderr ffmpeg complet en cas d'échec).
- **Vidage manuel du cache** films / séries depuis leurs pages respectives (les
  fichiers sur le disque ne sont jamais touchés ; un nouveau scan régénère le cache).
- **Réglages** : clé TMDB, mots-clés de repli, tables bits/pixel
  (live action + animation), profils CRF, encodages simultanés, **analyses de scan
  simultanées**, tag/réécriture du nom, dossier de travail
  local, pondérations.

## Prérequis

- **Python ≥ 3.11**
- **ffmpeg / ffprobe** compilés avec `libx265` **et** `libsvtav1`, accessibles via
  le `PATH` (ou configurés via `VLO_FFMPEG_PATH` / `VLO_FFPROBE_PATH`).
  Vérifier : `ffmpeg -hide_banner -encoders | findstr "libx265 libsvtav1"` (Windows)
  ou `| grep -E "libx265|libsvtav1"` (Linux).
  - Windows : builds [gyan.dev](https://www.gyan.dev/ffmpeg/builds/) « full » ou
    [BtbN](https://github.com/BtbN/FFmpeg-Builds).
  - Linux : le paquet `ffmpeg` de la distribution (Fedora : RPM Fusion ; la plupart
    des distributions l'incluent avec x265 et SVT-AV1).
- **Optionnel** : une clé API **TMDB** gratuite ([themoviedb.org](https://www.themoviedb.org/))
  pour la détection automatique animation/anime.

## Installation & lancement

Au premier lancement, un **assistant** guide les réglages de base (mot de passe,
ffmpeg, clé TMDB, première analyse).

### Windows

Télécharge **`VideoLibraryOptimizer-setup.exe`** depuis la
[dernière version](https://github.com/CWARPED/VideoLibraryOptimizer/releases/latest)
et lance-le : raccourci dans le menu Démarrer, lancement au démarrage de Windows
(option), désinstallation propre. Aucun droit administrateur, Python est inclus,
ffmpeg est téléchargé par l'assistant.

> Windows affiche « Windows a protégé votre ordinateur » (l'installateur n'est
> pas signé) : **Informations complémentaires → Exécuter quand même**.

Sans installation : le zip **`VideoLibraryOptimizer-portable.zip`** de la même
page (extraire, double-clic sur `start.bat`).

### Docker (NAS, serveur)

```bash
docker run -d --name vlo --restart unless-stopped -p 8077:8077 \
  -e PUID=1000 -e PGID=1000 \
  -v /chemin/config:/config -v /chemin/work:/work \
  -v /chemin/vers/Films:/media/Films \
  ghcr.io/cwarped/videolibraryoptimizer:latest
```

Puis ouvre `http://<adresse-du-serveur>:8077` : le premier appareil choisit le
mot de passe, et la bibliothèque est dans `/media/...`. L'image (amd64 et
arm64) contient Python et un ffmpeg complet (x265 + SVT-AV1).
`PUID`/`PGID` = propriétaire donné aux fichiers remplacés (`id -u` / `id -g`).
`/work` reçoit les fichiers temporaires : un disque rapide, avec la place de
deux fois ton plus gros film. Exemple `docker compose` :
[`packaging/docker/docker-compose.yml`](packaging/docker/docker-compose.yml).

### Linux avec pipx

```bash
pipx install videolibraryoptimizer     # nécessite Python 3.11+ et ffmpeg (x265 + SVT-AV1)
vlo --open-browser                     # http://127.0.0.1:8077
```

Les données vont dans `~/.local/share/videolibraryoptimizer`. Démarrage
automatique (service systemd utilisateur) :

```bash
curl -fsSL https://raw.githubusercontent.com/CWARPED/VideoLibraryOptimizer/main/packaging/linux/install-service.sh | bash
```

### Depuis les sources

`start.bat` (Windows) ou `./start.sh` (Linux) : crée l'environnement Python au
premier lancement, installe les dépendances, démarre le serveur et ouvre le
navigateur.

### Manuel

```bash
python -m venv .venv
.venv/bin/python -m pip install -e ".[dev]"        # Windows : .\.venv\Scripts\python.exe
.venv/bin/python -m vlo.main --open-browser         # http://127.0.0.1:8077
```

Les lanceurs (`start.bat`, `start.sh`, paquet portable) ne font que préparer
l'environnement : le démarrage lui-même (vérification de ffmpeg, ouverture du
navigateur, serveur) est le même code Python sur tous les systèmes
(`vlo.main:run`).

### Depuis un téléphone

L'interface s'adapte au téléphone (navigation en bas d'écran, listes en cartes,
gestes tactiles sur la carte) et peut s'ajouter à l'écran d'accueil comme une
application. Par défaut le serveur n'écoute que sur la machine elle-même
(`127.0.0.1`) ; pour y accéder depuis le téléphone sur le réseau local :

```bash
VLO_HOST=0.0.0.0 ./start.sh        # puis http://<ip-du-pc>:8077 sur le téléphone
```

**Mot de passe** : le premier appareil qui se connecte (autre que le PC) choisit
le mot de passe ; ensuite chaque appareil se connecte une fois (session de
90 jours). Le PC lui-même n'en a jamais besoin. Changer le mot de passe :
**Réglages → Accès depuis les autres appareils**, ou en ligne de commande
(`python -m vlo.main --set-password`) ; mot de passe oublié :
`python -m vlo.main --reset-password`. Ne pas exposer l'application sur
Internet (pas de HTTPS intégré).

### Démarrage automatique

Lance VLO avec le PC et le relance s'il plante ou ne répond plus (superviseur
`python -m vlo.main --supervise`, même code sous Windows et Linux). Les encodages
interrompus sont remis en file, un remplacement interrompu est annulé proprement.

```bash
packaging/linux/install-service.sh            # Linux (service systemd utilisateur)
#   réglages : ~/.config/vlo/vlo.env — journal : journalctl --user -u vlo -f
#   désinstaller : packaging/linux/install-service.sh --remove
```

```powershell
# Windows (tâche planifiée à l'ouverture de session, sans fenêtre) ; -Lan = accès téléphone
powershell -ExecutionPolicy Bypass -File packaging\windows\install-autostart.ps1 -Lan
```

## Distribution portable (zéro installation)

Pour un utilisateur sans Python ni ffmpeg : un paquet autonome qui s'extrait
n'importe où et se lance par double-clic.

Paquet **Windows uniquement** (sous Linux, `./start.sh` suffit).

**Pour l'utilisateur final** : extraire le zip, double-clic sur **`start.bat`**.
Au tout premier lancement, ffmpeg est **téléchargé automatiquement** (une seule
fois, ~80 Mo) ; les lancements suivants sont immédiats. Aucune installation de
Python n'est requise (un runtime est embarqué). Les mises à jour de ffmpeg se font
ensuite depuis **Réglages → ffmpeg**.

**Pour le mainteneur** : tout est construit par GitHub Actions
(`.github/workflows/release.yml`) quand un tag `vX.Y.Z` est poussé, avec la même
version dans `pyproject.toml` : zip portable + installateur Windows (Inno Setup,
`packaging/windows/installer.iss`) dans la release GitHub, image Docker sur
ghcr.io (et Docker Hub si les secrets `DOCKERHUB_USERNAME` / `DOCKERHUB_TOKEN`
existent), paquet sur PyPI (« trusted publishing », environnement `pypi`).

À la main sous Windows (PowerShell 7) :

```powershell
pwsh packaging/build_portable.ps1 -Zip      # -> dist/VideoLibraryOptimizer-portable.zip
iscc /DAppVersion=0.1.9 packaging\windows\installer.iss   # -> dist/VideoLibraryOptimizer-setup.exe
```

## Utilisation

1. **Scan** : saisir le chemin racine, lancer. (Coche **« Forcer la ré-analyse »**
   pour ré-évaluer des fichiers déjà en cache — nécessaire après avoir changé la
   clé TMDB ou les tables bpp.)
2. Le plus simple : **Mode simple**, choisir qualité ou espace et un temps, puis
   « Ajouter et lancer ».
   Ou à la main : **Films / Séries**, où les candidats sont triés par rendement
   (place gagnée par heure d'encodage). Coche les fichiers, saisons ou épisodes
   voulus, choisis le **codec** et le **profil**, « Ajouter ».
3. **Lancer** la file (bouton en haut de chaque page) : rien ne s'encode avant.
4. **File d'attente** : suivre la progression. Chaque job réencodé attend ta
   **validation** (rapport : gain, pistes, durée…) avant le remplacement.
   L'original reste intact tant que tu n'as pas validé.

## Comment la priorité est calculée

Pour chaque fichier : `bpp_réel = débit_vidéo / (largeur × hauteur × fps)`, comparé
à une **cible bits/pixel** par palier de résolution (table modifiable, distincte
pour le live action et l'animation). Le **surdébit** (`bpp_réel / bpp_cible`) et le
**gain d'espace estimé** sont combinés en un score unique (pondérations réglables).
Les fichiers déjà efficaces (surdébit < 1.1) et, par défaut, les fichiers
**Dolby Vision** sont exclus.

**Détection du type de contenu** : TMDB (genre Animation pour films et séries,
langue d'origine japonaise → anime). Sans clé, repli sur des **mots-clés** dans le
chemin (anime, animation, dessin animé, manga…). Toujours corrigeable manuellement.

## Architecture

```
backend/vlo/
  config.py            Réglages (env VLO_*)
  oscompat/            TOUT le code propre à Windows / Linux (pause, arrêt de ffmpeg
                       si l'app meurt, chemins longs, température CPU) — le reste
                       du code est commun aux deux systèmes
  core/                Modèles, enums, erreurs
  probe/               ffprobe + parsing (bitrate vidéo, HDR/DV, pistes, couleur)
  scan/                Walk récursif + cache, classifier films/séries
  metadata/            Client TMDB + détection mots-clés
  scoring/             Tables bpp (live/anim), estimation, score composite (pur)
  encode/              Construction args ffmpeg, runner (-progress), validation
  naming.py            Tag de sortie + réécriture des tokens de codec
  jobs/                File parallèle, machine à états, copie/remplacement sûr,
                       estimations, mode simple (planner), plage horaire / PC utilisé
  integrations/        Plex, Jellyfin, Sonarr, Radarr, notifications (optionnels)
  api/                 Endpoints FastAPI + WebSocket
  ws/                  Broadcaster pub/sub
  storage/             SQLite (cache scan, jobs, profils, réglages, métadonnées)
frontend/              UI web (vanilla JS, sans build) : Scan / Films / Séries / Carte / File / Logs /
                       Réglages — responsive (téléphone < 760 px), routes #/vue pour le bouton Retour
                       i18n.js + i18n-en*.js : traductions (le français est la langue source)
```

## Développement & tests

```bash
.venv/bin/python -m pytest                       # tout (unitaires + intégration)
.venv/bin/python -m pytest -m "not integration"  # sans ffmpeg
.venv/bin/ruff check backend tests               # lint
```

(Windows : `.\.venv\Scripts\python.exe` / `.\.venv\Scripts\ruff.exe`.) Les tests
propres à un système (Job Object Windows, `SIGSTOP`/`PR_SET_PDEATHSIG` Linux) sont
automatiquement ignorés sur l'autre.

**Traductions** : les textes de l'interface sont écrits en français dans
`t("…")` ; l'anglais est dans `frontend/i18n-en*.js`. `python tools/i18n_check.py`
liste les textes sans traduction (à lancer après avoir touché à l'interface).

**Règle de maintenance** : ne jamais tester `os.name` / `sys.platform` hors de
`vlo/oscompat/`. Si un comportement doit différer, ajouter une fonction dans
`oscompat` avec les deux implémentations côte à côte.

Les tests d'intégration génèrent de vrais clips via `ffmpeg lavfi` et exercent le
pipeline complet (encode x265 **et** AV1, validation, remplacement) — y compris
sous la `SelectorEventLoop` de Windows (mode `--reload`).

## Notes & avertissements

- **Encodage logiciel (CPU)** uniquement — x265/AV1 en preset lent, pour la
  qualité (pas de Quick Sync / NVENC / AMF). Le nombre d'**encodages simultanés**
  est réglable : un seul encode 1080p exploite mal un CPU 16c/32t, plusieurs en
  parallèle saturent mieux les cœurs.
- **AV1 vs lecture / transcodage** : l'AV1 gagne en taille mais est **plus exigeant
  à lire** — beaucoup d'appareils et de serveurs (ex. NAS à iGPU ancien) **ne
  décodent pas l'AV1 en matériel**, ce qui fait échouer ou ramer un transcodage
  côté serveur (Jellyfin/Plex). Pour une bibliothèque susceptible d'être
  **transcodée côté serveur**, préférer **HEVC x265** (décodage matériel quasi
  universel) ; le **8-bit** améliore encore la compatibilité de lecture.
- **HDR10** : métadonnées colorimétriques recopiées. **Dolby Vision** exclu par
  défaut (un réencode CPU casse souvent la métadonnée DV) — activable dans les
  réglages.
- **Sonarr / Radarr** relisent le dossier après un remplacement. Si leur profil
  de qualité attend encore une « meilleure » version, ils peuvent en retélécharger
  une, exactement comme avant le réencodage : ajuste le seuil du profil au besoin.
- Après validation, l'original est gardé en **corbeille** (`.vlo-corbeille`, à
  la racine du dossier scanné, même partage → déplacement instantané) pendant le
  délai choisi dans les réglages (0 = suppression immédiate). Pense à exclure
  ce dossier de Jellyfin/Plex s'il apparaît dans la bibliothèque. **Utilise
  l'outil à tes risques** : il modifie/remplace des fichiers de ta bibliothèque.

## Licence

Distribué sous licence **GNU Affero General Public License v3.0 (AGPL-3.0)** —
voir [`LICENSE`](LICENSE). En particulier, si tu héberges une version modifiée
accessible sur un réseau, tu dois en proposer le code source.
