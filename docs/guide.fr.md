# Guide d'utilisation

[English](guide.md) · [Retour au README](../README.fr.md)

Ce guide suit la branche `main`. Pas encore dans la 0.2.0-rc1 : l'exclusion de
fichiers, la détection du HDR10+ et des fichiers incomplets, la vue d'ensemble de la
carte, l'arrêt des encodages à faible gain, et les estimations de gain qui
s'améliorent avec tes encodages.

- [Accès depuis un téléphone](#accès-depuis-un-téléphone)
- [Démarrer avec l'ordinateur](#démarrer-avec-lordinateur)
- [Choisir quoi encoder](#choisir-quoi-encoder)
- [Profils et codecs](#profils-et-codecs)
- [La file d'attente](#la-file-dattente)
- [Remplacement et corbeille](#remplacement-et-corbeille)
- [Automatisation](#automatisation)
- [Plex, Jellyfin, Sonarr, Radarr](#plex-jellyfin-sonarr-radarr)
- [Réglages hors de l'application](#réglages-hors-de-lapplication)
- [Dépannage](#dépannage)

## Accès depuis un téléphone

Par défaut, VLO ne répond que sur l'ordinateur où il tourne. Pour l'ouvrir au
réseau local, règle `VLO_HOST=0.0.0.0` (voir
[plus bas](#réglages-hors-de-lapplication)), puis va sur
`http://<adresse-de-l-ordinateur>:8077`. Docker et le service Linux le font déjà.

Le premier autre appareil qui se connecte choisit le mot de passe ; ensuite chaque
appareil s'identifie une fois tous les 90 jours. L'ordinateur lui-même n'en a
jamais besoin. Pour le changer : **Réglages → Accès depuis les autres appareils**.
En cas d'oubli : `vlo --reset-password`, ou avec Docker :

```bash
docker exec -u 1000:1000 vlo vlo --reset-password    # tes PUID:PGID
```

N'expose pas VLO sur Internet : il n'a pas de HTTPS.

## Démarrer avec l'ordinateur

**Windows** : coche l'option dans l'installateur. Depuis les sources :

```powershell
powershell -ExecutionPolicy Bypass -File packaging\windows\install-autostart.ps1 -Lan
```

`-Lan` ouvre l'accès aux autres appareils, `-Remove` désinstalle.

**Linux** (service systemd utilisateur), une fois `vlo` installé :

```bash
curl -fsSL https://raw.githubusercontent.com/CWARPED/VideoLibraryOptimizer/main/packaging/linux/install-service.sh | bash
```

Il écoute sur le réseau local. Réglages : `~/.config/vlo/vlo.env`. Journal :
`journalctl --user -u vlo -f`. Depuis une copie du dépôt, lance
`packaging/linux/install-service.sh`, avec `--remove` pour désinstaller.

Dans les deux cas, VLO est relancé s'il plante. Les encodages interrompus
retournent dans la file et un remplacement interrompu est réparé.

## Choisir quoi encoder

VLO compare les bits par pixel de chaque fichier à une cible pour sa résolution.
Le rapport est le **surdébit** : à 3×, le fichier utilise trois fois ce qui
devrait suffire. Sous 1,1×, il est considéré comme déjà efficace.

Les listes sont triées par **rendement** : le gain estimé divisé par le temps
d'encodage estimé. Les deux estimations partent de tables de référence et
s'améliorent avec tes propres encodages terminés.

L'animation se compresse mieux et a ses propres cibles. Elle est détectée avec une
clé [TMDB](https://www.themoviedb.org/) gratuite, sinon d'après des mots du chemin
(anime, dessin animé…). Clique sur le badge de type d'un fichier pour le corriger.

**Exclure** retire les fichiers que tu ne veux jamais voir proposés ; tu peux les
réintégrer. La **Carte** montre où part la place.

Après un changement de clé TMDB, de cibles ou d'exclusions, relance un scan avec
**Tout ré-analyser**.

![Vue d'ensemble de la bibliothèque](images/map.fr.png)

## Profils et codecs

Un CRF plus bas donne une meilleure qualité et un fichier plus gros. Toutes les
valeurs se modifient dans les réglages.

| Profil | CRF x265 | CRF AV1 | Pour |
|---|---|---|---|
| Archive | 18 | 24 | la meilleure qualité |
| Light | 20 | 28 | Mode simple, « Qualité » |
| Balanced | 22 | 30 | un compromis |
| Compact | 26 | 36 | Mode simple, « Espace gagné » |
| Mini | 28 | 42 | de petits fichiers |
| Extreme | 32 | 46 | les plus petits, perte visible |

**HEVC ou AV1 ?** Les fichiers AV1 sont plus petits mais plus durs à lire :
beaucoup de téléviseurs, de box et de NAS ne savent pas les décoder en matériel, et
un serveur Plex ou Jellyfin qui doit les convertir peut saccader. Dans le doute,
prends HEVC. Le 8 bits passe sur plus d'anciens appareils ; le 10 bits est le choix
par défaut.

## La file d'attente

Ajouter des fichiers ne lance rien : appuie sur **Lancer la file** (ou **Ajouter et
lancer** en Mode simple). Tu peux mettre en pause, arrêter et relancer chaque
encodage ou toute la file.

- Les fichiers sont d'abord copiés dans le dossier de travail, ce qui aide quand
  la bibliothèque est sur un NAS. Si elle est sur un disque de cet ordinateur,
  désactive la copie dans les réglages.
- Deux encodages tournent en même temps par défaut. Davantage peut aider sur un
  processeur à nombreux cœurs.
- Après 3 minutes de vidéo encodée, un fichier qui gagnerait moins de 15 % est
  arrêté et n'est plus proposé. **Encoder quand même** passe outre ; la limite est
  dans les réglages.

## Remplacement et corbeille

Rien n'est remplacé avant ta validation, sauf si la validation automatique est
active. Ensuite VLO :

1. vérifie que l'original n'a pas changé depuis l'encodage ;
2. copie le nouveau fichier à côté, puis le relit pour comparer ;
3. déplace l'original dans `.vlo-corbeille`, à la racine du dossier scanné.

Les originaux y restent 14 jours, **et occupent toujours la place**. Le délai est
dans les réglages, avec un bouton pour vider la corbeille tout de suite. Avec
0 jour, l'original est supprimé dès la validation et ne peut plus être remis.

Si `.vlo-corbeille` apparaît dans Plex ou Jellyfin, exclus ce dossier là-bas.

## Automatisation

Dans **Réglages → Automatisation** :

- **Plage horaire** : encoder seulement entre deux heures, par exemple de 23:00 à
  07:00.
- **Pause quand le PC est utilisé** : les encodages se figent quand d'autres
  programmes chargent le processeur ou la carte graphique, puis reprennent. La
  charge graphique est lue sous Linux (AMD, NVIDIA) et sous Windows avec NVIDIA ;
  ailleurs, seul le processeur compte.
- **Validation automatique** : les encodages réussis remplacent l'original sans
  demander. La corbeille est obligatoire.

**Lancer maintenant** passe outre la plage et la pause jusqu'à l'arrêt de la file.

## Plex, Jellyfin, Sonarr, Radarr

Saisis leur adresse et leur clé dans les réglages, puis appuie sur **Tester**.
Après chaque remplacement, VLO leur demande de relire le dossier. Les dossiers sont
reconnus par leur nom : des chemins de montage différents ne demandent aucun
réglage.

Sonarr et Radarr peuvent retélécharger une version si leur profil de qualité en
attend encore une meilleure. Dans ce cas, ajuste le seuil du profil.

## Réglages hors de l'application

Presque tout est dans **Réglages**. Ces variables d'environnement sont lues au
démarrage :

| Variable | Défaut | Rôle |
|---|---|---|
| `VLO_HOST` | `127.0.0.1` | `0.0.0.0` pour autoriser les autres appareils |
| `VLO_PORT` | `8077` | port |
| `VLO_DB_PATH` | dans le dossier de données | fichier de la base |
| `VLO_WORK_DIR` | dans le dossier de données | fichiers temporaires |
| `VLO_FFMPEG_PATH`, `VLO_FFPROBE_PATH` | cherchés dans le `PATH` | un autre ffmpeg |

Exemple : `VLO_HOST=0.0.0.0 vlo`. Avec pipx sous Linux, le dossier de données est
`~/.local/share/videolibraryoptimizer`.

## Dépannage

- **ffmpeg manque ou est incomplet** : `ffmpeg -hide_banner -encoders` doit citer
  `libx265` et `libsvtav1`.
- **Le disque ne se vide pas** : vide la corbeille de VLO, puis celle du NAS s'il
  en a une.
- **Un fichier n'est pas proposé** : il est déjà efficace, exclu, en Dolby Vision,
  en HDR10+ ou incomplet.
- **Un encodage a échoué** : sa carte dans la file dit pourquoi ; **Logs** contient
  la sortie complète de ffmpeg. Joins-la si tu
  [ouvres un ticket](https://github.com/CWARPED/VideoLibraryOptimizer/issues).
