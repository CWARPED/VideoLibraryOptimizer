# VideoLibraryOptimizer

[![CI](https://github.com/CWARPED/VideoLibraryOptimizer/actions/workflows/ci.yml/badge.svg)](https://github.com/CWARPED/VideoLibraryOptimizer/actions/workflows/ci.yml)
[![Licence : AGPL v3](https://img.shields.io/badge/Licence-AGPL_v3-blue.svg)](LICENSE)

[English](README.md) · **Français**

Libère de la place dans une bibliothèque de films et de séries. VLO analyse tes
dossiers, repère les fichiers trop lourds pour leur résolution et leur durée, et
les réencode en HEVC (x265) ou en AV1. Tu vérifies le résultat avant qu'il
remplace l'original.

Il tourne sur ta machine (Windows, Linux ou Docker) et s'utilise dans un
navigateur, sur ordinateur ou téléphone.

![Liste des films, triée par place gagnée par heure d'encodage](docs/images/movies.fr.png)

## Ce qu'il fait

- **Classe les fichiers par rendement** : les gigaoctets libérés par heure
  d'encodage, pour commencer par les plus utiles.
- **Mode simple** : choisis qualité ou espace, et combien de temps le PC peut
  travailler. VLO choisit les fichiers.
- **Ne touche qu'à la vidéo** : même résolution ; pistes audio, sous-titres et
  chapitres sont tous copiés tels quels. La sortie est en MKV.
- **Vérifie avant de remplacer** : durée, pistes et lisibilité sont contrôlées,
  tu peux comparer avant/après, et l'original reste 14 jours à la corbeille.
- **Se fait oublier** : encodage la nuit seulement, ou pause quand tu utilises
  le PC.
- **S'intègre à ton installation** : prévient Plex, Jellyfin/Emby, Sonarr et
  Radarr des fichiers remplacés ; notifie par ntfy, Discord ou Telegram.

<p>
  <img src="docs/images/simple-mode.fr.png" alt="Mode simple" width="68%">
  <img src="docs/images/phone.fr.png" alt="Sur téléphone" width="21%">
</p>

## À savoir avant de commencer

- L'encodage utilise **uniquement le processeur** (ni NVENC, ni Quick Sync, ni
  AMF), pour la qualité. Compte des heures par film, et des jours pour une
  grande bibliothèque.
- Réencoder fait **perdre de l'information**. Les profils Archive et Light visent
  une image impossible à distinguer ; les plus légers échangent de la qualité
  contre de la place.
- La place n'est libérée qu'**une fois la corbeille vidée** (14 jours par défaut,
  réglable). Un NAS qui a sa propre corbeille peut garder les fichiers encore
  plus longtemps.
- Les fichiers Dolby Vision et HDR10+ sont ignorés par défaut, car le réencodage
  perd ces métadonnées. Le HDR10 simple est conservé. **La 0.2.0-rc1 ne détecte
  pas encore le HDR10+** : ne sélectionne pas ces fichiers.
- VLO modifie ta bibliothèque. Essaie d'abord sur quelques fichiers, et garde une
  sauvegarde de ce que tu ne peux pas retrouver.

## Installer

La version actuelle est une préversion, la **0.2.0-rc1**.

### Windows

1. Télécharge `VideoLibraryOptimizer-setup.exe` sur la page de la
   [version 0.2.0-rc1](https://github.com/CWARPED/VideoLibraryOptimizer/releases/tag/v0.2.0-rc1).
2. Lance-le. L'installateur n'est pas signé : si Windows affiche « Windows a
   protégé votre ordinateur », choisis **Informations complémentaires → Exécuter
   quand même**.

Aucun droit administrateur requis. Python est inclus et ffmpeg est téléchargé au
premier lancement. Pour ne rien installer, prends
`VideoLibraryOptimizer-portable.zip` sur la même page, extrais-le et double-clique
sur `start.bat`.

### Docker (NAS, serveur)

```bash
docker run -d --name vlo --restart unless-stopped -p 8077:8077 \
  -e PUID=1000 -e PGID=1000 \
  -v /chemin/vers/config:/config \
  -v /chemin/vers/work:/work \
  -v /chemin/vers/Films:/media/Films \
  -v /chemin/vers/Series:/media/Series \
  ghcr.io/cwarped/videolibraryoptimizer:0.2.0-rc1
```

- `/config` : la base de données, à conserver.
- `/work` : les fichiers temporaires. Prends un disque rapide, avec la place de
  deux fois ton plus gros film.
- `PUID` / `PGID` : propriétaire des fichiers remplacés (voir `id -u` et `id -g`).

L'image contient tout, pour amd64 et arm64. Il existe aussi un
[fichier Compose](packaging/docker/docker-compose.yml).

### Linux

Il faut Python 3.11 ou plus récent, [pipx](https://pipx.pypa.io), git, et un ffmpeg
avec x265 et SVT-AV1 (sous Fedora, celui de RPM Fusion).

```bash
pipx install git+https://github.com/CWARPED/VideoLibraryOptimizer.git
vlo --open-browser
```

## Premiers pas

1. Ouvre **http://localhost:8077** (ou `http://<adresse-du-serveur>:8077` avec
   Docker). Un assistant demande les réglages de base.
2. **Scanne** ton dossier de films ou de séries. Avec Docker, il est dans
   `/media`.
3. Clique sur **Mode simple**, fixe un objectif et une durée, puis **Ajouter à la
   file**. Ou coche toi-même les fichiers dans **Films** et **Séries**.
4. Appuie sur **Lancer la file**.
5. Quand un fichier est prêt, regarde l'**Aperçu**, puis **Valider et remplacer**.
   Un regret ? **Remettre l'original** depuis la file.

## Pour aller plus loin

- [Guide d'utilisation](docs/guide.fr.md) : accès depuis le téléphone, démarrage
  automatique, profils, HEVC ou AV1, automatisation, corbeille, dépannage.
- [Contribuer](CONTRIBUTING.md) (en anglais) : lancer depuis les sources, tests,
  architecture.
- [Signaler un problème](https://github.com/CWARPED/VideoLibraryOptimizer/issues)

## Licence

[AGPL-3.0](LICENSE). Si tu proposes une version modifiée sur un réseau, tu dois
aussi en proposer le code source.
