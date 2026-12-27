# Batmonitor

Une boîte de consommation Claude Code dans une fenêtre GTK 4, accrochée sous
la Konsole où tourne Claude Code (ou ouverte depuis le menu) : toutes les
sessions de la machine, les deux pourcentages publiés (session de cinq
heures, semaine), ce qui a été dépensé, et la machine (cpu, gpu, ram,
disques, réseau). Un seul `./install.sh`, aucune dépendance à un autre
projet, aucun sous-processus pour dessiner. Et pour Windows 10 et 11, un
programme portable (« Sous Windows »).

![La boîte ancrée sous la Konsole où tourne Claude Code](docs/ancree-sous-konsole.png)

## À quoi ça ressemble

Trois vues ; `v` passe de l'une à l'autre. Ces captures viennent du vrai
programme, lancé dans un bac à sable : le compte, les projets, la machine et
les chiffres sont inventés.

**boxes**, celle de chaque ouverture : la machine à gauche, Claude à droite.

![La vue boxes](docs/vue-boxes.png)

**system** : la machine seule.

![La vue system](docs/vue-system.png)

**graph** : le débit de tokens sur toute la fenêtre.

![La vue graph](docs/vue-graph.png)

La chauve-souris est une image, peinte dans les trois colonnes vides devant
`user@host`. La moitié vide d'un méter est le même `■` en `#404040` :
dépouillé de ses couleurs, un méter paraît plein.

## Installer, utiliser

```sh
./install.sh                 # fichiers, script KWin, entrée de menu, hook et status line de Claude Code
./install.sh --no-hook       # tout sauf le hook et la status line
./install.sh --no-apply      # ne touche ni au KWin qui tourne ni à la fenêtre (se déconnecter pour appliquer)
./install.sh --desktop-icon  # une copie sur le bureau en plus
./uninstall.sh               # tout retiré, hook, status line et entrée compris ; l'état reste
./package.sh [dossier]       # batmonitor-<version>.zip + .sha256 (dist/ par défaut)
batmonitor --version
```

- **D'abord** : `git clone https://github.com/totorock-91/batmonitor.git`, puis
  `cd batmonitor && ./install.sh`. Depuis l'archive d'une
  [release](https://github.com/totorock-91/batmonitor/releases) (celle de `package.sh`) :
  `unzip batmonitor-<version>.zip`, puis
  `cd batmonitor-<version> && ./install.sh`.
- **Pour essayer sans toucher à une installation** :
  `HOME=/tmp/fake XDG_DATA_HOME=/tmp/fake/.local/share ./install.sh --no-hook --no-apply`.

### Sous Windows

Dézipper `batmonitor-<version>-windows.zip`, pris dans la dernière
[release](https://github.com/totorock-91/batmonitor/releases), où l'on veut, puis
lancer `batmonitor.exe`. Rien à installer, aucun droit administrateur. Il n'est
pas signé : au premier lancement, SmartScreen peut demander de confirmer
(« Informations complémentaires », puis « Exécuter quand même »).

- **Tout ce qu'il écrit est dans son dossier `data\`** : l'état et le journal, et
  `box.conf` s'il y en a un, dans `data\batmonitor\`. Si ce dossier est protégé,
  c'est `%LOCALAPPDATA%\batmonitor`. Pour désinstaller, supprimer le dossier.
- Mêmes vues, mêmes touches, mêmes réglages que sous Linux. `disks_filter` y prend
  des lettres (`C: D:`, `exclude=E:`).
- **Ce qui n'y est pas** : l'ancrage sous le terminal, l'ouverture avec chaque
  session et sa coche. La fenêtre s'ouvre à la main ; relancée, elle revient au
  premier plan.
- **Pas de température du cpu** : Windows la réserve aux pilotes installés en
  administrateur. La carte graphique, elle, y est lue par une voie commune à
  toutes les marques (essayée sur une AMD).
- **Session et Week** demandent le fichier `.credentials.json` de Claude Code en
  ligne de commande. L'application de bureau n'en écrit pas : c'est alors `Bloc~`.
  Sinon, la status line les donne sans une requête. Elle n'est pas posée toute
  seule ; dans `%USERPROFILE%\.claude\settings.json` :
  `"statusLine": {"type": "command", "command": "C:/…/batmonitor-statusline.exe"}`.

### Ce qu'`install.sh` pose, et rien d'autre

| quoi | où |
|---|---|
| la fenêtre, l'ouvreur du hook, la status line | `~/.local/bin/batmonitor`, `batmonitor-open`, `batmonitor-statusline` |
| les modules et `bat.png` | `~/.local/share/batmonitor/` |
| le script KWin | `~/.local/share/kwin/scripts/batmonitor/` (index KPackage, clé `batmonitorEnabled` de `kwinrc`) |
| l'entrée de menu | `~/.local/share/applications/org.totorock.batmonitor.desktop` |
| l'icône | `~/.local/share/icons/hicolor/<taille>/apps/org.totorock.batmonitor.png` |
| le hook | `SessionStart` → `batmonitor-open`, dans `~/.claude/settings.json` (`CLAUDE_CONFIG_DIR` suivi) |
| la status line | `statusLine` → `batmonitor-statusline`, **seulement s'il n'y en a pas** (l'installateur le dit) |

- **`settings.json`** est relu puis écrit par un fichier temporaire, droits
  gardés et lien symbolique suivi. Un second passage n'ajoute pas de second
  hook : il est reconnu par son nom, et mis à jour s'il est sous un ancien
  chemin.
  Illisible ou d'une autre forme que prévu, il est laissé tel quel :
  l'installation va au bout, rouvre la fenêtre, et sort en erreur (2.9.9).
- **`uninstall.sh`** retire la status line seulement si c'est la nôtre et dit
  ce qu'il a retiré. Il attend la fin de la fenêtre avant de décharger KWin,
  efface la clé de `kwinrc` et connaît les trois noms de `qdbus`.
- **L'état (`~/.local/state/batmonitor`) n'est jamais effacé.** Il porte le
  cache de quota (le jeter coûte une requête `/usage`), le zoom et le
  journal. Pour repartir de rien, `rm -rf` à la main.
- **`install.sh` ferme une fenêtre ouverte avant de recharger KWin, et la
  rouvre à la fin.** L'ordre compte : c'est le script KWin qui rend ses
  lignes à la Konsole quand la fenêtre part. Une fenêtre restée ouverte à
  travers un rechargement gardait la Konsole raccourcie et restait épinglée.
- **La réouverture est ancrée** (`batmonitor-open --always`) si KWin dit que
  la fenêtre l'était et que l'installation tourne dans une Konsole. KWin le
  dit par `box_anchored` : le `keepAbove` de la fenêtre de ce pid, trouvée
  par `/WindowsRunner` puis `getWindowInfo` ; à défaut, la ligne de
  commande.
- **Sinon elle est libre**, et KWin la pose où il veut. Chaque réouverture
  coûte une requête `/usage`.

### Ce qu'on voit et ce qu'on règle

| quoi | comment |
|---|---|
| ouverture sous la Konsole de Claude Code | lancer `claude` dans une Konsole : la boîte s'ancre dessous et la Konsole lui prête des lignes, rendues à la fermeture. Glisser la boîte la décroche |
| ouverture avec chaque session | la coche `☑ open with claude`, en bas à droite (un clic) ; gardée dans `window.json` (`open_with_claude`) |
| avant toute session | menu des applications → **batmonitor** (`batmonitor-open --free`, libre) |
| une seule fenêtre pour la machine | une seconde ouverture le dit et ne fait rien |
| trois vues | `v` : graph → boxes → system → graph. Chaque lancement ouvre **boxes** |
| zoom | `Ctrl` `+`/`=`, `Ctrl` `-`, `Ctrl` `0` (retour à la cellule de 14 px), `Ctrl` + molette ; gardé dans `window.json` |
| opacité du fond | `~/.config/batmonitor/box.conf` : `opacity = 0.85` (de 0.1 à 1.0), appliquée dans le dixième de seconde |
| notifications | session à 90 %, pleine, puis remise à zéro ; une fois par fenêtre, même cachée |
| Session et Week au niveau de `/usage` | par la status line que pose `install.sh` (qui affiche `context 9%` sous le prompt) |
| `/usage` tapé dans Claude Code | sa réponse sert de rafraîchissement gratuit |
| journal | `~/.local/state/batmonitor/window.log`, daté, mis de côté à 256 Ko par l'ouvreur |
| interrupteurs de code | `frame.SHOW_HOST`, `frame.MARK_COLUMNS = 0` (chauve-souris), `render.OUTER_FRAME` |

### Prérequis et portabilité

Une seule exigence : un python3 avec PyGObject et GTK 4, en 4.12 ou plus. Sans
GTK 4, `install.sh` s'arrête ; avec un GTK plus ancien que 4.12, il prévient et
continue.

| système | commande |
|---|---|
| Ubuntu, Debian | `sudo apt install python3-gi gir1.2-gtk-4.0` |
| Fedora | `sudo dnf install python3-gobject gtk4` |
| Bazzite, Kinoite, Silverblue | déjà là |

Vérifié sur Bazzite, et en conteneur sur Ubuntu 24.04 et 25.10 (GTK 4.14 et
4.20 : le banc de fenêtre passe sans changement).

Cinq règles tiennent l'installation portable ; ne pas les défaire.

1. **La première ligne des scripts installés est le chemin absolu du python3
   qui importe `gi` + GTK 4** (`/usr/bin/python3` d'abord), écrit par
   `install.sh`. Pas `#!/usr/bin/env python3` : Homebrew ou un venv peuvent
   passer devant dans le `PATH`, sans PyGObject. Les sources gardent `env`.
2. **KWin est facultatif.** Sans `kpackagetool6` (GNOME) ou avec Plasma 5
   (Kubuntu 24.04), le script KWin est sauté avec une note. `plasmashell
   --version` n'est lancé qu'avec un écran : sans écran, Qt abandonne et
   laisse un coredump.
3. **D-Bus passe par `gdbus`**, fourni avec GLib. `qdbus` n'est que le repli,
   sous trois noms : `qdbus`, `qdbus6`, `/usr/lib/qt6/bin/qdbus`.
4. **Le dossier des claims n'est jamais le dossier d'état.** Sans
   `XDG_RUNTIME_DIR`, le repli est `~/.local/state/batmonitor/run/` ; avant,
   `live_claims()` effaçait `claude-quota.json` et `window.json`. Un pid n'est
   vivant que si son programme (1er ou 2e argument de `cmdline`) s'appelle
   `batmonitor` ou `batmonitor-open`. Le claim en cours d'écriture porte un
   nom caché.
5. **Les rafraîchisseurs de quota sont récoltés** (`claude_usage._CHILDREN`,
   `reap_children()`). Sans `waitpid`, chaque requête laissait un zombie.

Limites qui restent ailleurs :

- l'ancrage ne connaît que Konsole (ni Ptyxis ni GNOME Terminal) ; ailleurs,
  la fenêtre s'ouvre par le menu ;
- la ligne gpu ne connaît qu'amdgpu. Avec Intel ou NVIDIA, le groupe gpu est
  absent et le reste intact ;
- il faut une police monospace parmi Adwaita Mono, Noto Sans Mono et DejaVu
  Sans Mono, sinon c'est le `monospace` de fontconfig. DejaVu Sans Mono, seule
  sur un Ubuntu nu, n'a pas de braille : les graphes y sont en blocs
  (`box.BRAILLE_FITS`, mesuré au départ, 2.9.9). Avant, une police plus large
  prenait sa place, et les lignes débordaient ;
- les lettres gardent leur largeur exacte (`_exact_letters`, 2.9.9) : sans
  consigne, Pango arrondit chacune au pixel, et sur cent colonnes le dessin
  sort de la fenêtre. C'est le cas avec GTK 4.14 ; un GTK récent ne le fait que
  si ses réglages le demandent (`gtk-font-rendering=manual` dans un
  `gtk-4.0/settings.ini` : de quoi le rejouer). `gtk-hint-font-metrics` n'y
  change rien en 4.14 : il y est déjà à non ;
- `~/.local/bin` hors du `PATH` ne gêne pas : le hook a des chemins absolus.

**Revérifier Ubuntu sans Ubuntu.**

- Image `ubuntu:24.04` avec `python3-gi gir1.2-gtk-4.0 fonts-dejavu-core
  fontconfig desktop-file-utils xdg-user-dirs libglib2.0-bin procps`, un
  utilisateur non root, puis `./install.sh`.
- Pour le banc de fenêtre, passer le socket Wayland
  (`-v $XDG_RUNTIME_DIR/$WAYLAND_DISPLAY:…`, `--security-opt label=disable`),
  avec **`--userns=keep-id --user root`**, et lancer la fenêtre sous l'uid
  1000 (`ubuntu`). Sans `keep-id`, l'erreur `add_provider_for_display:
  Argument 0 does not allow None` n'est pas un défaut.
- Les heures du journal y sont en UTC.
- Pièges : `zipfile.extractall` perd les droits d'exécution (`unzip` les
  garde) ; `tests/install_test.sh` se lance avec bash ; le conteneur n'a pas
  de `.credentials.json`, et c'est ce qui a fait trouver un plantage de
  `_adopt`.

## Pour modifier le projet

- **Ce `README.md` est le seul document du projet** depuis 2.9.4 : mode
  d'emploi, pièges, décisions, versions. `CLAUDE.md` est un lien vers lui.
  Claude Code le lit à chaque session ouverte dans ce dossier, donc il doit
  rester **court et juste**. Une leçon apprise va dans la section qu'elle
  concerne, une version livrée ajoute sa ligne dans « Versions ». Pas de
  nouveau `.md`.
- **Rien de personnel ici** : ni nom de machine, ni chemins, ni montants d'un
  compte, dans le texte comme dans les captures. Les notes propres à une
  machine vont dans `CLAUDE.local.md`, que Claude Code lit aussi et que git
  ignore.
- Le code, les commentaires, les noms de fichiers et les messages des scripts
  sont en anglais ; ce document et les messages de commit, en français.
- **Une machine de référence, et une seule** : Bazzite (Fedora atomic) + KDE
  Plasma 6 (Wayland) + GPU AMD. Toute affirmation de performance vaut pour
  elle. L'installation vise aussi Ubuntu 24.04 et suivantes, vérifiée en
  conteneur.
- **Mesurer avant d'affirmer.** Plusieurs hypothèses raisonnables se sont
  révélées fausses à l'épreuve ; elles sont écrites plus bas pour ne pas être
  retentées.
- **Ne pas redémarrer la fenêtre installée pour essayer** : chaque démarrage
  coûte une requête `/usage` (voir « Pièges du code »). Passer par le banc ou
  par une fenêtre jetable sur un écran virtuel.

## Architecture

| fichier | rôle |
|---|---|
| `src/bin/batmonitor` | la fenêtre (`Gtk.Application` `org.totorock.batmonitor`) : minuteries, grille, zoom, notifications, serveur D-Bus `SetCovered`, `MarkedLabel` (chauve-souris, coche) ; `VERSION` |
| `src/bin/batmonitor-open` | l'ouvreur : hook `SessionStart`, `--free` (menu), `--always` ; le claim ; la rotation du journal |
| `src/bin/batmonitor-statusline` | la status line : écrit `claude-live.json` et `context/<session>.json`, affiche `context N%` |
| `src/lib/box.py` | ce que cette fenêtre dit, et elle seule : les trois vues, la cadence des lectures, les carrés, les disques sur fils, rtk, les notifications, `nudge_quota` |
| `src/lib/frame.py` | les lectures machine (cpu, gpu, ram, disques, réseau, uptime, rtk) et la boîte claude ; extrait le 2026-09-21 du fond d'écran animé dont vient le dessin |
| `src/lib/render.py` | le dessin : méters, dégradés, braille, bordures, markup Pango ; même origine |
| `src/lib/claude_usage.py` | transcripts, sessions, agents, shells, prix, endpoint `/usage` ; même origine |
| `src/lib/win.py` | les lectures de Windows (cpu, carte graphique, ram, disques, réseau, processus), la notification, la fenêtre ; importé là-bas seulement (2.10.0) |
| `src/windows/` | le programme Windows : `launch.py` (journal, instance unique), `portable.py` (`data\`), `statusline.py`, `batmonitor.spec` et `build.sh` (PyInstaller, sous MSYS2) |
| `src/kwin/` | le script KWin (`contents/code/main.js` ; `metadata.json` avec `"KPackageStructure": "KWin/Script"`) : ancrage, prêt de lignes, glisser, `SetCovered` |
| `src/desktop/` | l'entrée de menu (`@BIN@` remplacé par `install.sh`) |
| `src/icons/` | `source.png` → `make_icons.py` (Pillow, jamais lancé par `install.sh`) → `bat.png` + `hicolor/` |
| `tests/` | `check.sh` (lance tout), `install_test.sh`, `kwin_harness.py`, `window_harness.py` ; `check_windows.sh`, `windows_harness.py`, `hidden.py` |
| `.github/workflows/check.yml` | la CI : `tests/check.sh` et `tests/check_windows.sh` à chaque PR et à chaque push sur `main` |

**Indépendance, depuis le 2026-09-21.**

- `src/lib` porte les quatre modules dont la fenêtre a besoin. Avant,
  `box.py` importait ceux d'un fond d'écran animé : il fallait installer
  l'autre projet, et une fonction renommée là-bas cassait celui-ci.
- Partis à l'extraction : le réseau (revenu en 2.2.0, écrit ici), les
  processus, tmux, et **les noms du matériel**. Ces derniers emportaient
  `lspci` : **la fenêtre ne lance aucun sous-processus**, et son seul enfant
  est le rafraîchisseur de quota. Ne pas réintroduire un nom de matériel sans
  mesurer ce qu'il rouvre.

**`~/.local/state/batmonitor/claude-live.json` est aussi une interface** : un
autre programme peut le lire. Garder ce chemin et ses clés : `at`, puis
`five_hour` et `seven_day`, chacune avec `percent` et `resets_at`.

### Fichiers d'état et de réglages

| chemin | contenu |
|---|---|
| `~/.local/state/batmonitor/claude-usage.json` | le scan des transcripts (offsets, compteurs, échantillons), `STATE_VERSION` 13 ; écrit toutes les 30 s (`SAVE_SECONDS`) et à la sortie |
| `…/claude-quota.json` | la dernière réponse de `/usage`, et la pause en cours |
| `…/claude-live.json`, `…/context/` | écrits par notre status line, donc absents si une autre est en place |
| `…/window.json` | `cell` (le zoom) et `open_with_claude`. Plus la vue : une clé `view` restée est effacée |
| `…/notices.json` | les notifications déjà dites, par fenêtre |
| `…/window.log` | le journal daté (`batmonitor:`) |
| `…/hardware.cache` | lu une fois au démarrage s'il existe ; rien ne l'écrit plus, gardé exprès |
| `~/.config/batmonitor/box.conf` | les réglages, syntaxe de `btop.conf` (`clé = valeur`). Absent par défaut, chaque lecture a son défaut. Une clé est à nous, `opacity` ; les autres sont celles de btop (`disks_filter`, unité de température…) |
| `$XDG_RUNTIME_DIR/batmonitor/window.pid` | le claim de la fenêtre |

**Le nom : Batmonitor depuis 2.0.0 (2026-09-30), « totomonitor » jusqu'à
1.1.0.**

- En minuscules partout : commandes, identifiant `org.totorock.batmonitor`,
  script KWin, titre `batmonitor #<pid>`, dossiers, journal. « Batmonitor »
  seulement dans les titres et le menu.
- Rien dans le code ne migre une ancienne installation. Sur une machine qui a
  totomonitor : lancer son `uninstall.sh`, puis
  `mv ~/.local/state/totomonitor ~/.local/state/batmonitor` (ce qui garde le
  cache de quota), idem pour `~/.config`, puis `./install.sh`.

## Pièges du code

### `frame.py` a été écrit pour un processus par frame

- La fenêtre est résidente : un cache « pour la durée du processus » vaut
  pour toute la session. Trois valeurs ont été fausses ainsi :
  - la charge cpu, figée par `_CPU_JIFFIES` ;
  - les réglages, ceux du démarrage pour toujours (`_CONFIG`) ;
  - `TEMP_SCALE` et `CHECK_TEMP`, jamais posés.
- D'où **`frame.reset_frame_caches()` puis `apply_settings()` à chaque
  frame**, dans `box.build()`.
- Toute lecture ajoutée doit se demander d'où elle vient : un cache, ou un
  fichier écrit par un autre programme, peut être périmé sans le dire.
- `hw_fixed` est voulu : ce sont des valeurs sysfs qui ne changent pas tant
  que la carte est dans la machine.
- Les caches de `box.py` sont **datés**, et chaque entrée meurt sur son âge :
  `GPU_TTL` 0,2 s, `CPU_TTL` 0,5 s, `MEM_TTL` 1 s, `DISK_TTL` 5 s.
- Les minuteries internes sont en `time.monotonic()`.

### Lancer `src/bin/batmonitor` charge les modules installés

- Le script met `~/.local/share/batmonitor` devant `src/lib` dans
  `sys.path`.
- Un lanceur de test doit donc importer **`claude_usage, frame, box`**
  depuis `src/lib` d'abord, comme `window_harness.py`, puis vérifier
  `box.__file__`.
- Le 2026-09-28, six mesures ont été faites sur une fenêtre qui n'affichait
  qu'une `AttributeError`.

### Chaque démarrage de la fenêtre coûte une requête `/usage`

- « La première passe compte comme du mouvement », et `_ASKED` est une
  variable de processus.
- Le 2026-09-22, six redémarrages en 25 minutes ont valu 960 s de pause et
  22 minutes de chiffres figés.
- Grouper les redémarrages, ou passer par le banc.

### Le script KWin ne se met pas à jour tout seul

**Mettre à jour.**

- Copier le dossier ne suffit pas : il faut `kpackagetool6
  --type=KWin/Script --install|--upgrade`.
- `metadata.json` doit porter `"KPackageStructure": "KWin/Script"`. Sans
  ça, `isScriptLoaded` répond `false` pendant que `kwinrc` dit
  `Enabled=true`.
- `reconfigure` ne relit pas un script déjà chargé. `install.sh` désactive,
  reconfigure, réactive, reconfigure, puis **vérifie**.

**Déboguer.** Il n'y a pas de `print()` lisible.

- Une géométrie se lit sans sonde : `/WindowsRunner`
  (`org.kde.krunner1.Match`) donne les identifiants, et
  `org.kde.KWin.getWindowInfo` la position, la taille, la classe et
  `keepAbove` (pas la tuile).
- Pour le reste, une sonde. Un petit Python possède le nom
  `org.totorock.probe` (`Gio.bus_own_name`) et sert une méthode `Say(s)`.
  Le script de sonde est chargé par `org.kde.kwin.Scripting.loadScript`,
  lancé par `Script<id>.run`, et appelle
  `callDBus("org.totorock.probe", "/probe", "org.totorock.probe", "Say", texte)`.
  `unloadScript` le retire.

**Le vrai script se joue sur un KWin imbriqué, sans rien à l'écran.**

- Le montage est celui de `check.sh` (bus privé, `kwin_wayland
  --virtual`). Attendre que `org.kde.KWin` soit pris sur le bus : le socket
  arrive avant.
- `loadScript` d'un petit script qui pose l'hôte à `windowAdded`
  (`100,0 1200×1400`), puis de `main.js`.
- Trois fenêtres GTK :
  - un faux hôte ;
  - une fausse boîte : identifiant `org.totorock.batmonitor`, titre
    `batmonitor #<pid de l'hôte>`, qui possède
    `org.totorock.batmonitor.w<pid>` et imprime `SetCovered` ;
  - une fenêtre plein écran.
- Lu sur KWin 6.8.2 puis 6.8.3 : boîte à `100,1178 1200×256`, `keepAbove` ;
  hôte raccourci puis rendu à 1400 ; `SetCovered` vrai sous le plein écran,
  puis faux.
- Ces fichiers d'essai n'ont pas été gardés dans le projet.

**Essayer une variante sur la vraie machine sans toucher au script
installé.**

- Une copie avec un autre `PREFIX`, chargée par `loadScript`, et une fausse
  boîte titrée de ce préfixe.
- Le glisser se joue par `slotWindowMove` + `ydotool`. Le socket de
  `ydotoold` doit avoir un chemin court (moins de 108 caractères, sinon il
  est tronqué sans rien dire).
- Une souris qu'on bouge pendant l'essai déplace la fenêtre.

### La fenêtre ne doit jamais couvrir le bas de la Konsole

C'est là que sont le prompt de Claude Code et les lignes sous lui. Le script
KWin **raccourcit la Konsole** pour se faire une place, puis **rend les
pixels en quantité**, pas en hauteur absolue, pour ne pas défaire un
redimensionnement fait entre-temps. Chacun des points suivants a été payé
par une fuite :

- **La restauration passe par `workspace.windowRemoved`**, pas par
  `box.closed`. Ce dernier est émis pendant la destruction, et une géométrie
  posée là est ignorée : la Konsole perdait des lignes à chaque ouverture,
  1398 → 976 px.
- **`release()` pose `detached` avant d'appeler `giveBack()`.** La
  géométrie rendue revient en `host.frameGeometryChanged`, donc en `place()`,
  qui reprenait aussitôt les lignes. Tout chemin qui rend des pixels passe
  par `release()`.
- **`asked`.** Une Konsole est un client Wayland : elle ne prend sa nouvelle
  hauteur qu'une frame plus tard, et `frameGeometry` rend l'ancienne
  jusque-là. Le `place()` suivant comptait alors le prêt deux fois (270 px
  prêtés, 540 comptés). `hostGeometry()` compte une hauteur demandée comme
  faite, `giveBack()` compris.
- **Une Konsole pavée qu'on attrape quitte sa tuile**, et KWin lui rend sa
  taille d'avant. Un changement de hauteur pendant un glisser signalé
  (`carried`, `carriedFrom`) n'est jamais le nôtre : le prêt part avec la
  tuile.
- **Pendant le glisser de la Konsole** (`host.move`), `place()` ne fait que
  porter la boîte, sans plancher.
- **Au lâcher** (`interactiveMoveResizeFinished` après un `Started` en
  déplacement), si la boîte ne tient plus dessous, la paire **remonte**. Le
  raccourcissement ne reste que pour une Konsole trop haute. Avant 2.4.1,
  200 px de glisser coûtaient 371 px de hauteur.
- **Pendant le glisser, l'écart passe à `windowSnapZone + DRAG_SLACK`**
  (30 px ici). À `GAP` (6 px), la boîte était dans la zone d'aimantation de
  KWin (10 px), et la Konsole tremblait.
- Les signaux de KWin passent l'ancienne géométrie en argument : `place`
  n'y est donc pas branché directement.
- Redimensionner la Konsole à la main : la boîte lui fait mur.
- **Laissés, en 2026-09-28** — des choix, pas des défauts :
  - une Konsole plus courte que `MIN_HOST` (320 px) n'est pas raccourcie, et
    la boîte se pose sur son bas ;
  - une Konsole maximisée n'est pas remaximisée ;
  - `taken` ne fait que croître ;
  - un `HOME` avec espaces ou `&` n'est pas traité.

### Pas d'ancrage quand la place sous la Konsole est à un voisin

- `roomTaken()` regarde la bande sous l'hôte, jusqu'au plancher de la zone de
  travail. Si une fenêtre normale et non réduite s'y trouve, `anchor()` ne
  fait rien : pas de `keepAbove`, aucun signal, aucune ligne prise. La boîte
  s'ouvre en fenêtre ordinaire.
- Mesuré sur trois Konsole en 2×2 : avant cette règle, la boîte se posait sur
  le voisin puis se décrochait.
- **Un voisin commence là où la Konsole s'arrête.** Une fenêtre dont le haut
  est plus de `GAP` au-dessus du bas de l'hôte est *derrière* lui. Depuis
  2.3.2, un Dolphin maximisé ne bloque donc plus rien.
- **Une fenêtre à opacité 0 n'est pas un voisin** (2.4.2). C'est le cas du
  pont `xwaylandvideobridge` de Plasma, 640×360 au milieu de l'écran. Le test
  porte sur l'opacité, pas sur les `skip*` : un voisin légitime peut être hors
  de la barre des tâches.
- La décision est prise **une fois, à l'ouverture**, et jamais reprise.
- Écartés : raccourcir l'hôte quand même, et caler la boîte en bas de
  l'écran.

### Le glisser de la boîte

- Ce KWin expose `interactiveMoveResizeFinished` (avec `Started`,
  `Stepped`, `move`, `resize`). Là où ce signal existe, **il est le seul
  juge**.
- L'écart géométrique (`DRIFT`, 8 px) n'est que le repli, et il absorbe le
  premier écart : KWin termine son propre placement après `windowAdded`.
- **Ne jamais armer les deux** : la fenêtre se décrochait à la seconde où
  elle s'ouvrait.
- Pendant un glisser (`box.move || box.resize`), on ne replace rien.
- Glisser la boîte la décroche pour de bon : la Konsole récupère ses pixels
  et `keepAbove` tombe.

### La boîte est une fenêtre ordinaire

- Elle est dans la barre des tâches, le pager et alt-tab. **Ne jamais
  remettre `skipTaskbar` / `skipPager` / `skipSwitcher`** : réduite, elle
  n'avait plus rien pour la rappeler.
- Elle survit à la Konsole qui l'a ouverte : fermer la Konsole la décroche.
- Elle survit à la session claude : il n'y a pas de hook `SessionEnd`.
- Elle ne se ré-ancre jamais : son titre perd son pid au bout de
  `ANCHOR_SECONDS` (6 s).
- Une boîte ouverte par le menu n'est ancrée à rien.
- **Une seule fenêtre pour la machine**, par le claim `window.pid` ;
  `live_claims()` compte tous les fichiers du dossier.

### Une boîte recouverte ralentit (2.5.0)

**Le problème.** KWin ne suspend pas une fenêtre seulement recouverte. Mesuré
sous une vidéo plein écran : 5,7 % d'un cœur, dessinée 5 fois sur 5. GTK ne
relaie `SUSPENDED` qu'à la minimisation.

**C'est donc le script KWin qui le dit.**

- Il vise toute fenêtre de classe `org.totorock.batmonitor`
  (`resourceClass`), ancrée ou non. Le banc (`…batmonitor.bench`) n'est
  jamais visé.
- La boîte est **recouverte** quand une seule fenêtre au-dessus d'elle dans
  `workspace.stackingOrder` la contient toute, et que cette fenêtre est
  normale, non minimisée, d'opacité 1, sur le bureau courant. Elle l'est
  aussi quand elle est sur un autre bureau. Pas d'union de plusieurs
  fenêtres.
- C'est réévalué sur ces signaux de chaque fenêtre : `frameGeometryChanged`,
  `minimizedChanged`, `fullScreenChanged`, `opacityChanged`,
  `desktopsChanged`, `stackingOrderChanged`.
- Et sur ceux de `workspace` : `windowAdded`, `windowRemoved` (la partante
  exclue), `currentDesktopChanged`, `windowActivated`. Ce KWin n'a pas de
  `workspace.stackingOrderChanged`.
- C'est envoyé au changement seulement (`told`, par pid), et une fois à
  l'arrivée :
  `callDBus("org.totorock.batmonitor.w<pid>", "/org/totorock/batmonitor", "org.totorock.batmonitor.Window", "SetCovered", bool)`.

**Côté fenêtre.**

- Elle possède ce nom, et sert l'objet par `register_object_with_closures2`.
  `register_object` est déprécié depuis GLib 2.84 ; il reste le repli pour
  Ubuntu 24.04.
- Recouverte, elle dessine toutes les `COVERED_INTERVAL_MS` (2 s) au lieu de
  la cadence de la vue. Mesuré : 0,5 %.
- **Ralentie, jamais arrêtée** : KWin ne connaît pas la transparence par
  pixel, et une Konsole translucide passe pour un mur.
- Le focus annule un « recouverte » resté debout.

**Pour voir ce que KWin lui dit** :
`dbus-monitor --session "type='method_call',interface='org.totorock.batmonitor.Window'"`.

**Connu et laissé.**

- `SetCovered false` arrive deux fois à l'ouverture : celui de l'ancrage,
  puis l'envoi d'arrivée.
- Pendant ce temps, les carrés gardent des points espacés de 2 s.

### Les disques sont lus sur des fils (2.9.3)

- « Local » ne veut pas dire « répond toujours ». Le 2026-11-28, un montage
  FUSE (`fuseblk`, un disque USB en NTFS) a tenu `statvfs` plus de 30 s. Sur la
  boucle GTK, c'était la fenêtre entière gelée, et le banc en état `D`.
- `frame.disk_mounts` choisit les montages, sur la boucle. Le filtre de
  `box.conf` y est lu puis passé : les réglages ne se lisent pas de deux
  fils.
- `frame.disk_row` fait le `statvfs`, sur un fil par disque, avec une attente
  de `DISK_WAIT` (0,25 s).
- Un disque qui ne répond pas garde ses derniers chiffres (pas de ligne s'il
  n'a jamais répondu). **Aucun second fil tant que le premier attend.** Le
  journal dit `not answering` puis `answering again`, une fois chacun.
- Un fil n'est pas un sous-processus.
- **Un point de montage se lit comme le noyau l'écrit** (2.9.8) : espace,
  tabulation, saut de ligne et `\` y sont en octal (`\040`), et le reste tel
  quel, UTF-8 ou non. Un nom avec un `\` ou une espace insécable n'avait pas
  de ligne ; un nom qui n'est pas de l'UTF-8 faisait disparaître tous les
  disques.
- `read_disks()` reste d'un seul tenant pour qui n'est pas la fenêtre.
- **Pas de partages réseau** : un NFS mort bloque dans le noyau. Il faudrait
  les lire dans un enfant avec un délai ; ici, il n'y a pas d'enfant.

### Ce qui lit les fichiers de Claude Code vérifie chaque champ

- `_scan`, `_sessions` et `_agent_reading` valident la forme de tout avant la
  moindre écriture (`_count`).
- Trois défauts que ça a corrigés :
  - une ligne de transcript inattendue (`"input_tokens": "7"`) était
    recomptée à chaque frame ;
  - de même un `sessionId` qui n'est pas un texte (2.9.6) ;
  - un `startedAt` en texte vidait tout le cadre claude.
- `_sessions` a sa propre garde dans `collect()`.
- **Une faute qui dure se dit une fois** : `claude usage unavailable` ou
  `scan failed` au changement, `readable again` au retour.
- Une session vivante est reconnue au programme lancé (`_is_claude` :
  `claude`, `…/claude/versions/…`, `…/claude-code/…`, dans les deux premiers
  arguments).

### L'horloge peut reculer (2.9.6)

- Une machine dont l'horloge matérielle est à l'heure locale peut démarrer
  avec une heure d'avance après un changement d'heure, jusqu'à ce que NTP
  réponde.
- Tout ce qui se disait « moins de N secondes depuis » attendait alors que
  l'heure revienne : une heure sans scan, sans lignes de tâches, sans quota.
- `_recent()` refuse donc une date à venir. Pour ce qu'un autre processus a
  écrit, `CLOCK_SLACK` (60 s) d'avance est admis. Des chiffres publiés plus
  loin dans le futur sont tenus pour périmés, et redemandés.
- Ce qui ne compare que des durées dans un même processus utilise
  `time.monotonic()`, et n'est pas concerné.

### Windows (2.10.0)

- **Un seul code, deux jeux de lectures.** `frame.py` et `claude_usage.py`
  remplacent, sous Windows, leurs fonctions qui lisent `/proc` et `/sys` par
  celles de `win.py`, sous les mêmes noms et dans les mêmes formes. Une lecture
  ajoutée d'un côté est à ajouter de l'autre.
- **Tout `open()` d'un fichier de Claude Code dit `encoding="utf-8"` et
  `opener=_SHARED`.** Sans le premier, « Été » se lit « Ã‰tÃ© », et certaines
  lettres font échouer la lecture. Sans le second, nos lectures font échouer les
  écritures de Claude Code, qui remplace ses fichiers.
- **`_replace`, pas `os.replace`** : Windows refuse de remplacer un fichier que
  quelqu'un lit. Un quota perdu ainsi est une requête pour rien.
- **GTK y oublie `set_default_size` une fois la fenêtre ouverte** : le zoom ne
  l'agrandissait pas. Toute taille passe par `_ask_size`.
- **La barre de titre y est dans la fenêtre** : sa hauteur (`_bar`) se retire de la
  place du dessin, sans quoi le bas du cadre est coupé. De même sous Linux là où le
  bureau la laisse à la fenêtre, comme GNOME : la CI l'a montré sur Ubuntu 26.04.
- **GTK y arrondit l'échelle de l'écran à l'entier** : à 150 %, il dessine à 100 %.
  `UNIT` rattrape le reste.
- **Aucune police de Windows n'a le braille** : le programme porte Adwaita Mono
  (`fonts/`, licence OFL). Les sources lancées sans elle dessinent en blocs.
- Le dessin y est logiciel (cairo) : GTK n'y a pas pris la carte graphique sur la
  machine d'essai. Mesuré là : 5 à 6 % d'un cœur, 0 % réduite.
- Les compteurs de performance se demandent par leur nom anglais
  (`PdhAddEnglishCounterW`) : ceux que Windows montre sont traduits.
- L'outil PowerShell de Claude Code se reconnaît à `__claudeCodeScript` dans sa
  ligne de commande ; son texte est hors de portée, la ligne porte donc le
  programme qui tourne, ou `powershell`. L'outil Bash de Git et rtk n'y ont pas été
  essayés.

## Le quota : Session et Week

### L'endpoint limite le débit, et un refus coûte cher

- Mesuré le 2026-09-21 : onze requêtes à 30 s d'écart, toutes acceptées. À
  10 s, refusé dès la première, et les refus ont duré au moins neuf minutes.
- Le 2026-09-28 : une requête refusée 60 s après une acceptée, session au
  travail.

**Le rythme : une minute partout, depuis le 2026-09-30, demandé** en
connaissant les refus.

- `ACTIVE_QUOTA_TTL` et `IDLE_QUOTA_TTL` (dans `box.py`), `QUOTA_TTL` et
  `QUOTA_BACKOFF_FIRST` (dans `claude_usage.py`) valent tous 60 s.
- Les deux constantes de palier bougent ensemble, et le banc le vérifie.
- `nudge_quota()` demande quand il y a du travail, avec ce plancher. Le
  travail, c'est l'un de ceux-ci :
  - des compteurs de transcript qui bougent ;
  - une session `busy` (un transcript est écrit par tour, pas pendant) ;
  - une session `waiting` ;
  - un agent qui tourne.
- Au repos, elle demande au même rythme.
- `_ASKED` n'est posé que si une requête est vraiment partie
  (`refresh_quota_async()` rend `True`).

**L'escalier après un refus.**

- Premier palier 60 s, puis le double à chaque refus : 120, 240, 480…
  jusqu'à `QUOTA_BACKOFF_MAX` (1800 s).
- Un `Retry-After` **utile** (≥ `QUOTA_BACKOFF_MIN`, 30 s) est la réponse.
  Les deux formes de la RFC sont lues : des secondes ou une date HTTP.
- **Sous le plancher, il est traité comme une absence.** Cet endpoint répond
  `Retry-After: 0` : pris au mot, c'est une boucle ; ramené au plancher,
  c'est une pause qui ne s'élargit jamais.
- Avant le 2026-09-22, le code faisait `max(escalier, asked)`, l'inverse de
  son commentaire : vingt secondes demandées étaient payées de quatre
  minutes.

**Chaque refus est écrit, daté, dans `window.log`** (par `claude_usage.log`,
jumeau de `frame.log`), avec le statut, la pause, et qui l'a décidée :

```
… batmonitor: quota refresh refused (_QuotaUnavailable 429): waiting 60s (Retry-After 0s is under the 30s floor, first step)
… batmonitor: quota refresh refused (_QuotaUnavailable 429): waiting 120s (no Retry-After, doubling)
```

- `doubling` n'apparaît que quand la pause a doublé (2.9.1) : `grep
  doubling` compte les vrais doublements.
- **Un jeton expiré ne demande rien, et le dit une fois par jeton** (2.9.5) :
  `Claude login expired at <date> <heure> - Session and Week wait for a
  Claude Code session to renew it`. Claude Code renouvelle son jeton (8 h) à
  chaque démarrage, et personne quand aucune session ne tourne : une fenêtre
  ouverte par le menu sans claude lancé ne peut rien rafraîchir. Avant, ce
  cas ne laissait aucune trace.
- Seules les lignes de la fenêtre sont datées ; l'avertissement `radv` vient
  de Mesa, et un `Gdk-WARNING` sur une couche Vulkan, du chargeur Vulkan.

**Ce qui ne doit pas changer** :

- le plancher de `nudge_quota` ;
- la requête dans un enfant détaché ;
- le verrou, rendu si l'enfant ne part pas ;
- un refus **garde** les chiffres précédents au lieu de les effacer ;
- un fichier d'identifiants sans jeton ne lance rien ;
- le jeton va à l'endpoint et pas plus loin : `urllib` répète les en-têtes
  d'une requête vers l'hôte d'une redirection, d'où
  `add_unredirected_header` (2.9.6).

### Trois sources qui ne coûtent rien, avant l'endpoint

1. **La status line, quand c'est la nôtre.**
   - Claude Code passe à sa commande `statusLine` les pourcentages lus dans
     les en-têtes de **chacune de ses réponses** :
     `rate_limits.five_hour.used_percentage` et `resets_at`.
   - `batmonitor-statusline` écrit `claude-live.json`, avec `at` = l'heure
     de l'appel. Elle affiche `context N%`
     (`context_window.used_percentage`), ou `context 0%` avant la première
     réponse.
   - **Un relevé plus ancien que le nôtre n'est ni écrit ni repris** (2.9.9,
     `_outdated`, et `outdated` dans la status line). Claude Code la relance
     aussi sans réponse (Maj+Tab, fenêtre arrivée à son reset, minuterie), avec
     les chiffres de la dernière réponse de cette session-là : une session au
     repos ramenait 80 % à 40 %, sous l'heure de l'instant. Le signe : un
     pourcentage plus bas (de plus d'un point) dans la même fenêtre, ou un
     reset antérieur. Plus vieux que dix minutes, les nôtres ne priment plus.
   - Laissé : le même chiffre redonné par une session au repos passe pour
     frais, et retarde d'une minute au plus la requête suivante.
   - Elle écrit aussi `context/<session_id>.json`, dont la fenêtre tire la
     barre de la session (« Les lignes Claude »).
   - `_adopt_live()` reprend le fichier s'il est plus récent que le cache,
     pas du futur, et vieux de moins de dix minutes. Il ne remplace que les
     deux fenêtres, et garde crédits, plan et pause. En travail : zéro
     requête.
   - Claude Code **omet** une fenêtre dont le reset est passé, jusqu'à la
     réponse suivante. Une lecture sans `five_hour`, alors que la nôtre est
     échue, n'est donc pas reprise.
   - Le pourcentage y a une décimale ; la notification l'arrondit (`%.0f`)
     comme la barre.
2. **`/usage` tapé dans Claude Code.**
   - Claude Code écrit la réponse dans `~/.claude.json`
     (`cachedUsageUtilization`, avec `fetchedAtMs`).
   - `_adopt_cached_usage()` la reprend si elle est plus récente que la
     nôtre, du même compte (`accountUuid` contre `oauthAccount`), et vieille
     de moins de `QUOTA_STALE_AFTER` (10 min). La pause en cours est gardée.
   - Le fichier est gros : il n'est relu que s'il a changé, au plus toutes
     les `ADOPT_TTL` (10 s).
   - C'est un bonus, pas une source régulière.
3. **Le repli `Bloc~`.**
   - Sans aucun chiffre publié, la barre du bloc de cinq heures, estimé
     depuis les transcripts.
   - Un `~` après `Session` ou `Week` signale un quota périmé.

Un autre programme qui demande le même endpoint pour le même compte partage la
limite : les deux se refusent l'un l'autre (mesuré le 2026-09-30).

### `extra` et `allowance` : deux choses opposées

| | ce que c'est | où ça vit |
|---|---|---|
| **extra** | de l'argent : `spend.used` contre `spend.limit`, ce que le compte paie au-delà d'une fenêtre pleine (« usage credits ») | publié par `/usage` |
| **allowance** | un budget hebdomadaire de travail en priorité basse, en %, qui passe le mur **sans être facturé** | en-têtes `anthropic-ratelimit-unified-slow-budget-*`, en mémoire de Claude Code, **dans aucun fichier** (cherché le 2026-09-22 : transcripts, sessions, `~/.claude.json`, `at_wall=1`) |

- **`extra` s'affiche dans l'en-tête pour deux raisons indépendantes** :
  - Session ou Week à 90 % ou plus (`frame.CREDITS_AT`) ;
  - **ou** les crédits au-delà de leur propre plafond (`used >= limit`). Vu
    le 2026-09-21, avec des barres calmes.
- Un `limit` à zéro est un plafond non publié, pas un plafond nul.
- **`extra off`** quand `enabled: false`.
- Une `utilization` peut dépasser 1 (travail en priorité basse) :
  `_window_at` lit sans borner, et seul le dessin borne.
- Pas de barre `Extra` ni `Allowance` : essayée et retirée le 2026-09-22.

### Les notifications de bureau

Trois notifications, sur la session de cinq heures, chacune **une fois par
fenêtre** :

| quand | titre | corps |
|---|---|---|
| ≥ 90 % (`NOTIFY_AT`) | `Claude session at 92%` | ce qui reste, et l'heure du reset |
| ≥ 100 % (`frame.EXTRA_AT`) | `Claude session is full` | l'heure du reset, et ce qui paie (`Extra usage is off…`, ou le solde) |
| après le reset d'une fenêtre annoncée | `Claude session reset` | on peut reprendre (une nouvelle pendant 15 min seulement) |

- Une fenêtre est reconnue à son `resets_at` **arrondi à la minute** :
  l'endpoint le publie avec une fraction qui varie d'une réponse à l'autre.
- La décision est dans `box.session_notice()`. L'envoi est dans
  `Window._notify` : un appel D-Bus asynchrone à
  `org.freedesktop.Notifications` (pas de `notify-send`), avec `replaces_id`
  et l'indice `desktop-entry`.
- Ce qui a été dit est gardé dans `notices.json`.
- **Fenêtre cachée, elles continuent** : une minuterie discrète
  (`QUIET_SECONDS`, 10 s) appelle `box.quiet_tick()`.
- Passer directement au mur ne dit que le mur.
- La semaine n'a pas de notification.

## Ce que la fenêtre coûte

| poste | valeur |
|---|---|
| processeur, visible | ~3 % d'un cœur (3,1 % le 2026-10-20, vue boxes 88 × 23) ; 3,5 % à l'ouverture ; 5,6–6,0 % dans une grande fenêtre (1280 × 1440) |
| processeur, minimisée / recouverte | 0,5 % / ~0,5 % |
| mémoire | ~33 Mo privés, 52–74 Mo de PSS |
| disque | 0 octet lu (tout est en cache), 1,45 Ko/s écrits |
| réseau | une requête `/usage` par minute au plus |

**Chaque vue a sa cadence** (`VIEW_INTERVAL_MS`) : graph à 100 ms, boxes et
system à 200 ms. Rien n'y bouge plus vite que la charge gpu ; la vue boxes à
100 ms coûtait 5,9 %. `_switch_view` relance la minuterie à la cadence de la
nouvelle vue.

**À ne pas défaire.**

- **Le dessin s'arrête quand la fenêtre n'est pas visible** :
  `_watch_visibility` coupe sur `SUSPENDED` ou `MINIMIZED`, et relance avec
  une frame immédiate.
- **`SAVE_SECONDS = 30`.** À 5 s, cela faisait un demi-gigaoctet écrit par
  jour. Un crash perd au plus 30 s de comptage, reconstructible. La fermeture
  et `SIGTERM` sauvegardent (`claude_usage.flush()`).
  Un état impossible à écrire reste en mémoire (2.9.9) : sans fichier à
  relire, chaque frame relisait toutes les transcriptions.
- **Aucun sous-processus pour dessiner.**
- **Jamais d'alternance gras / normal évitable** (2.5.1).
  - Pango paie chaque passage d'une police à l'autre, pas le texte. À
    88 × 59 : 834 segments gras sur 1732, 18,4 ms ; tout gras ou rien, 4,2 ms.
  - D'où `render._grid_row_html` et `render.INKLESS` : une cellule sans
    encre (espace, espace insécable, braille vide) rejoint le segment où elle
    tombe.
  - Un trait de plus dans une bordure ne coûte rien ; un `<b>` au milieu
    d'une rangée coûte une bascule par rangée.
- **Les transcripts.** La liste est relue une fois par seconde (`LIST_TTL`) ;
  le contenu des fichiers connus, à chaque frame. Un transcript intouché
  depuis `DORMANT_AFTER` (120 s) n'est regardé que toutes les
  `DORMANT_EVERY` (2 s).
- **Les caches et clés qui tiennent la frame** :
  - `_blocks_for` a sa clé sur `_BUCKETS_GEN` ;
  - le GPU est découvert une fois (refait sur échec, ou toutes les 60 s) ;
  - un JSON n'est reparsé que si son inode, son mtime ou sa taille change
    (`_json_by_stat`), et que ce mtime a plus d'un dixième de seconde
    (`_settled`, 2.10.0) : deux écritures dans un même battement d'horloge
    laissent le même. Tout cache tenu derrière un mtime suit cette règle ;
  - `box.conf` coûte un `stat` par frame ;
  - l'en-tête Claude est construit une fois par frame ;
  - `render.styled` écrit du Pango directement ;
  - le markup est mémorisé par ligne (`_ROW_MARKUP`), et les attributs
    Pango par cellule ;
  - `_latest_window_size` est tenu derrière le mtime du dossier ;
  - rtk est sommé par tranches.
- **La largeur minimale ne fait que grandir dans une vue** (`self.cols`).
  Remesurée à chaque frame, elle oscillait de 77 à 78 colonnes, et tout le
  dessin respirait avec.

**Essayé et écarté, mesures à l'appui.**

- Ne redessiner que si le rendu a changé : 98 frames sur 99 changent.
- `GSK_RENDERER=cairo` : 12 Mo de moins, 30 % de processeur en plus.
  **vulkan reste** ; l'avertissement `radv` est sans conséquence, et ngl ou
  gl ne font pas mieux.
- Un widget à soi au lieu du `Gtk.Label` : 7 % de gain seulement.
- Retirer l'ombre CSD : rien.
- AT-SPI : ne coûte rien sans écouteur.
- Lire `gpu_busy_percent` moins souvent : 0,6 ms de processeur par lecture
  (le pilote interroge le firmware), mais c'est la seule source de la charge
  gpu.
- Construire les `AttrList` à la main au lieu du markup.

**Pièges de mesure.**

- Lire `Pss` dans `smaps_rollup`, jamais `VmSize`. `VmSize` dit 1,28 Go,
  dont 638 Mo d'arènes jamais touchées.
- **`layout.set_markup(m)` puis `set_attributes(a)` remplace les attributs
  du balisage.** Une mesure hors GTK disait 2,4 ms pour 18 réelles. Fusionner
  comme GtkLabel : police et interligne d'abord, puis chaque attribut de
  `Pango.parse_markup`.
- Un changement de rendu se vérifie contre une **référence dorée**, entrées
  figées (horloge, capteurs, réseau, jiffies, état Claude ; le script d'essai,
  `golden.py`, n'a pas été gardé dans le projet).
  - La sortie doit être identique au caractère près, et au pixel près sous
    Vulkan et GL.
  - cairo, lui, arrondit la position des segments d'un sous-pixel.
- Un A/B se fait en fenêtres jetables alternées, deux passes.
- Aucune mesure de processeur sur l'écran virtuel n'a encore été comparée à
  l'écran réel : à vérifier avant de s'y fier.

## Ce qui est tranché à l'affichage

Chaque point a été demandé tel quel. Ne pas le défaire ni le reproposer sans
qu'on le redemande.

### Les vues et le cadre

- **Trois vues, et `v` pour passer** de l'une à l'autre (graph → boxes →
  system). **Chaque lancement ouvre boxes** (`box.DEFAULT_VIEW`), et la vue
  n'est pas gardée. `_switch_view` remet `self.cols` à zéro.
- **Un même cadre, aux mêmes colonnes, dans les trois vues** :
  - chauve-souris et `user@host` en haut à gauche, à `BORDER_MARGIN` (3) du
    coin ;
  - l'heure en haut à droite, à la même distance (`_tail`, `_header_html`) ;
  - le cadre extérieur vert (`render.OUTER_FRAME = True`). Sans cadre, ou en
    orange : essayé, refusé.
- **L'uptime** : `system ─ uptime : 03:48:45` (`1d 03:48:45` passé un jour),
  dans la bordure du bas du cadre system, vues boxes et system. **Jamais dans
  la vue graph** (essayé à droite de l'heure, retiré).
- **La vue boxes.** Un en-tête sans rien de Claude, puis deux cadres côte à
  côte.
  - À gauche, `system` :
    - `cpu` en GHz ; `gpu` = la VRAM **utilisée** ; température et charge à
      côté ;
    - `ram` **utilisée** ; chaque disque **libre** ;
    - puis le total et le **% utilisé**, compté comme `df` (sur
      `used + free`) ;
    - en colonnes fixes (`_line_cells`, `MIDDLE_W` 7) ;
    - puis quatre carrés : cpu, gpu, ram, net.
  - À droite, `claude` : les lignes Session, Week, Burn et les sessions, un
    carré `burn`, et le solde `extra` dans sa bordure du haut, **seulement
    quand les crédits sont actifs**. Pas d'`extra off` dans cette vue
    (retiré).
  - **Les deux cadres portent leur nom dans leur bordure du bas** (`system`,
    `claude ─ modèle ─ effort ─ rtk …`). Les petits carrés portent le leur en
    haut.
  - **Tout est centré au caractère près** (`box_top(center=True)`,
    `BOX_PAD`). `box_top` centre avec `(fill - 1) // 2`.
  - **Les carrés remplissent la largeur, un espace entre eux.** Des carrés
    plus étroits ont été défaits : « c'était plus aéré ».
  - Largeur minimale `CLAUDE_MIN_W` (44) ; 88 colonnes sans rtk.
- **La vue system** : le cadre system seul, aussi large que le cadre
  extérieur, avec des carrés plus hauts (`SYSTEM_SQUARE_H` 6) et le tableau
  centré au-dessus. Pas de plancher `MIN_COLS`.
- **La vue graph**, la vue d'origine.
  - Les méters (Session, Week, Burn, sessions) dans un bloc centré de largeur
    fixe (`STATS_MAX_W` 66), sur un graphe de débit qui occupe toute la
    fenêtre.
  - La ligne machine ferme le cadre.
  - Les groupes Claude (`claude ─ modèle ─ effort`) suivent `user@host` à
    écart fixe (`box_top(..., gap=)`).
  - `extra` / `extra off` près du mur.
- **Les informations remplissent toujours la fenêtre** (2.4.0).
  - La **grille minimale** (`box.LAST_NATURAL`, `self.min_cols` et
    `self.min_rows`) fixe la cellule (`_fit`).
  - Puis la fenêtre demande à `box.build(cols, view, rows)` toute la grille
    que sa surface contient (`_plan`). Le surplus va :
    - en vue boxes, moitié-moitié entre les deux cadres pour la largeur, aux
      carrés et au `burn` pour les rangées ;
    - en vue system, aux carrés ;
    - en vue graph, au graphe.
  - `_size_for` et `_hold_shape` partent de la grille minimale, jamais de la
    grille dessinée. Sinon, la fenêtre ne ferait que grandir.
  - Budget : `FILL_MAX_CELLS` = 240 × 60. Au-delà, c'est la cellule qui
    grossit.
  - Quand la vue a besoin de plus que prévu, `refresh` replanifie et
    reconstruit une fois dans la même frame : jamais de débordement.
- **La fenêtre ne coupe jamais le dessin.**
  - La cellule n'a pas de plancher.
  - `MIN_CELL` (7) est une taille minimale **de la fenêtre** (`_hold_shape`),
    recalculée quand la boîte gagne ou perd une ligne.
  - Le `ScrolledWindow` est sans barres, exprès.
- **Le zoom est un plafond sur la cellule.**
  - `_fit` prend `min(ce qui tient, zoom)`.
  - Un cran vaut ×1,1 (`ZOOM_STEP`), et part de la cellule que la fenêtre
    tient (`_fit`), pas de `self.zoom` : dans une fenêtre rétrécie à la main,
    `Ctrl -` agrandissait le texte avant 2.9.7. Des crans à moins de
    `ZOOM_HOLD` (0,1 s) l'un de l'autre s'ajoutent : la fenêtre n'a pas encore
    pris la taille du précédent, et une touche tenue en perdrait.
  - **La molette se compte en crans entiers** (`DISCRETE`, 2.9.8) : GTK
    additionne les morceaux. Une molette haute résolution envoie un cran en
    huit événements, un pavé tactile soixante par seconde ; à un pas par
    événement, un seul cran menait le texte de 14 à 30. Au pavé, un cran vaut
    dix pixels de glissement, la règle de GTK et de Qt.
  - Il est gardé dans `window.json`, **pas dans `box.conf`**, qui est le
    fichier de l'utilisateur.
  - **`DEFAULT_CELL = 14`** depuis 2.3.2 (18 avant, « trop grand »).
  - Un zoom gardé l'emporte : c'est la première chose à regarder si la
    fenêtre s'ouvre « trop grande ». `Ctrl 0` le remet à `null`.
- **L'opacité est celle du fond, pas du texte** (`opacity` dans `box.conf`,
  de 0.1 à 1.0, lue à chaque frame). Mesuré à l'écran : un mélange
  exactement linéaire, `α·#0d0f11 + (1-α)·ce qu'il y a derrière`.
- Le label porte la classe CSS **`box`, jamais `frame`** : les thèmes bordent
  `.frame` d'un pixel.

### L'en-tête et la ligne machine

- **`user@host` et la chauve-souris ouvrent l'en-tête, à gauche**
  (`frame.marked_note()`, groupe de gauche de `box_top`).
  - Les groupes Claude le suivent à écart fixe (4 traits).
  - `box.build()` mesure l'en-tête avec la note, et une marge entre les deux
    bouts.
  - Pas de `left` dans l'en-tête : il a été retiré pour faire la place. Une
    barre `Left` a été essayée puis **annulée** : ne pas la retenter.
- **La chauve-souris est une image** (`bat.png`), pas un caractère.
  - `frame.marked_note()` garde `MARK_COLUMNS` (3) colonnes vides plus une
    espace.
  - `MarkedLabel` (`bin/batmonitor`) retrouve ces colonnes dans le texte
    **mis en page**, à chaque `snapshot`, et y peint l'image
    (`append_scaled_texture`, trilinéaire, `MARK_HEIGHT` = 0,72 d'une
    rangée). Elle suit donc le zoom et le centrage.
  - Une note effacée n'a pas de chauve-souris. Sans `bat.png`, les colonnes
    restent vides, et le journal le dit une fois.
  - La sortie texte de `build()` montre quatre espaces à sa place.
- **Les groupes d'en-tête ne sont ni gras ni plus clairs** : `TITLE_COLOR`
  `#9aa4ae`, sous `MAIN_FG` `#cccccc`. Seuls les traits sont gras.
  - « Un ou deux points plus petit » est **impossible** dans un pavage
    monospace : 76 colonnes un point plus petites finissent 5,5 colonnes
    trop court.
  - « Petit » se rend donc par la couleur. Le gras a la même avance que le
    normal.
- **Les groupes sont séparés par un trait, dans le fil de la bordure** :
  `╭─ premier ─ second ─╮`. Essayés avant : des pièces d'angle, `│`,
  `╷`/`╵`. La ligne machine joint ses lectures par un `-` ASCII : deux
  tirets, deux sens. S'ils se confondent un jour, changer l'un des deux, pas
  les espaces.
- **La ligne machine** (vue graph) :
  `╰──── cpu 2.9/5.2 - 40°C - --% ─ gpu 0.9/8.0 - 56°C - 4% ─ ram 4.1/31.2 ───╯`.
  - Un groupe par composant, **le cpu d'abord** : la ligne coupe par la
    droite, donc la ram part la première.
  - **La charge vient en dernier** dans son groupe.
  - Calée à gauche derrière `BORDER_MARGIN` traits. Les nombres ne sont pas
    rembourrés : le remplissage de droite absorbe ce qu'un chiffre gagne.
  - `--%` la première seconde : il faut deux échantillons de `/proc/stat` à
    0,8 s d'écart (et `CPU_STALE` après un trou).
- **Toute bordure centrée garde `BORDER_MARGIN` colonnes de chaque côté** :
  la fenêtre s'élargit plutôt que de comprimer.
- **Pas de nom de matériel** (`gpu`, `cpu`, `ram`). Le modèle de la carte
  coûtait dix colonnes, et `lspci`.
- **Les cadences des lectures** :
  - `GPU_TTL` 0,2 s ;
  - `CPU_TTL` 0,5 s : la fréquence cpu change dix fois par seconde, et la
    regarder, c'est regarder du bruit ;
  - `MEM_TTL` 1 s.
- **La charge cpu est mesurée ici**, sur `/proc/stat`. Avant le 2026-09-21,
  elle venait d'un fichier écrit par un autre programme, et restait figée sans
  lui.

### Les carrés machine (vues boxes et system)

- **Ils bougent** (2.1.0) :
  - un point **par frame** (`HISTORY_STEP` 0,18 s) ;
  - la charge cpu mesurée sur ce pas (`_GRAPH_JIFFIES`) ;
  - un **tapis** d'un point sous chaque point pris
    (`graph_rows(..., floor=True)`) ;
  - une échelle **racine carrée** fixe (`box._curve` : 25 % à mi-hauteur,
    10 % au tiers). Pas à l'échelle du pic : le bruit passerait pour du
    travail.
- Écartés : des carrés plus hauts, et un grand graphe sous le cadre.
- L'historique est **en mémoire**. Il est vidé à chaque bascule de vue, et
  après un trou de plus de `HISTORY_GAP` (5 s) : une fenêtre cachée ne prend
  aucun point, et au retour, l'avant se recollait à l'après.
- **Le carré net** (2.2.0, « le download vers le haut, le up vers le
  bas »).
  - Dessin : `render.mirror_rows`, aux couleurs download / upload du thème
    Default de btop, prises à partir de leur milieu.
  - Il compte **les cartes** : les interfaces qui ont un `device` dans
    `/sys/class/net/`. Ni `lo` ni les tunnels, sinon le trafic serait compté
    deux fois. Sans aucune carte, tout sauf `lo`.
  - **Échelle logarithmique fixe** (`box._log_rate`), de `NET_FLOOR`
    (10 Kio/s) à la vitesse du lien (`frame.read_link_speed`, relue toutes
    les 10 s ; 1 Gb/s par défaut).
  - Les deux échelles linéaires ont été écartées. Fixée au lien, rien ne se
    dessine ; ajustée au pic, un filet remplit la boîte.
  - Un tapis des deux côtés : une machine au repos est une ligne au milieu.
  - Le débit est un écart de compteurs entre deux points, jamais négatif.
  - Pas de chiffre dans le carré, ni de ligne `net` dans le tableau. En mode
    `block`, des demi-cellules.
- **Les disques** sont choisis par une règle figée le 2026-09-30
  (`frame.disk_mounts`).
  - Un par périphérique `/dev/`, sous `/`, `/sysroot`, `/home` ou `/var` de
    préférence.
  - Le `disks_filter` de btop, avec un défaut à nous
    (`exclude=/boot /boot/efi`).
  - Nommés par leur partition (`nvme0n1p2`, pas `/dev/mapper/luks-…`).
  - Relus toutes les 5 s, sur des fils (voir les pièges).

### Les lignes Claude

**La structure.**

- Session, Week, Burn, puis une ligne par session.
- Pas de barre TOKENS, CACHE ni Sortie : retirées. C'était un étalon
  inventé, ou une composition — pas une part de plafond qu'on pilote.
- **Une fenêtre dont le reset est passé, ou sans `resets_at`, dit `Reset`**,
  et sa barre tombe à zéro. L'en-tête suit la même règle depuis 2.9.1
  (`frame._window_at`).

**Burn** (2.8.0, « le nombre total de tokens en K consommés par toutes les
sessions »).

- À droite, les tokens du **bloc de cinq heures**, toutes sessions
  confondues, fermées et sous-agents compris, en milliers
  (`frame.kilo_tokens`, `1251k`).
- Ce sont des tokens **neufs** : entrée + sortie + écriture de cache, sans
  les relectures.
- **La barre reste le débit**, rapporté à son pic.
- Le carré `burn` (vue boxes) dit `burn ─ 1251k ─ 17.99$` : le coût **au
  tarif de l'API**, pas ce que le compte paie. Il n'a pas de tapis : son zéro
  doit se lire comme le calme.
- Le coin du graphe de la vue graph porte le **débit courant** (`1.2k/m`),
  pas l'échelle (`max …/m`, essayé), et seulement si la série n'est pas vide.

**Le débit.**

- Une EMA de constante `RATE_TAU_SECONDS` (3 s). À 20 s, elle faisait un
  plateau.
- Plancher `RATE_FLOOR`, 60 tokens/min. Sans lui le graphe ne se vide
  jamais : l'EMA est asymptotique, et le dessin est mis à l'échelle de son
  propre maximum.
- **Soit le graphe, soit sa ligne de base**, jamais les deux.

**Le méter : un seul glyphe, `■`**, vif pour le plein et `#404040` pour le
vide. Proposé de le changer (piste en `·`, blocs partiels, repère à 80 %) :
**refusé**. Pour vérifier une proportion, compter les couleurs vives dans le
HTML, jamais les glyphes.

**Une ligne de session.**

- **Étiquetée par son projet** : `basename(session["cwd"])`, pas le nom de
  session (`batmonitor-a3`). Un nom long est coupé avec `…`
  (`my-weather-…`).
- **Toutes les sessions ont leur ligne** (2.7.0) : la coupe à quatre perdait
  toujours la dernière ouverte.
- **Sa barre est la part de sa fenêtre de contexte, le chiffre même de Claude
  Code.**
  - `round((input + cache_write + cache_read) / taille × 100)`, borné à 100,
    arrondi au demi supérieur comme `Math.round` (`frame.context_share`).
  - **La taille est celle à laquelle Claude Code compacte, pas celle du
    modèle** (2.9.8). Depuis 2.1.336, son `used_percentage` se rapporte à la
    fenêtre d'auto-compactage : 400 k par défaut pour un modèle d'un million,
    ou ce que dit `/autocompact`. Il ne donne pas cette taille, mais le
    pourcentage et les jetons dont il est fait : `_window_size` la tire des
    deux. Avant, la barre disait 12 % quand Claude Code disait 30 %.
  - Après un `/compact`, il n'annonce plus de jetons jusqu'à la réponse
    suivante : le dernier chiffre connu reste.
  - **Prise sur le dernier tour de la réponse** (2.9.2, `_reading`, pour les
    sessions comme pour les agents). Une réponse qui a consulté l'advisor
    détaille ses tours dans `usage.iterations`, et le niveau du haut somme
    deux fois le contexte.
  - Claude Code prend le dernier tour qui n'est ni `advisor_message` ni
    `compaction`, s'il est `message` ou `fallback_message` avec ses quatre
    comptes valides. Sinon, le niveau du haut.
  - Tout cela vient de `context/<session_id>.json`, écrit par notre status
    line et élagué après huit jours. Sans pourcentage encore, c'est la fenêtre
    du modèle.
  - Sans taille à elle, une session emprunte celle de la dernière à avoir
    répondu (`_latest_window_size`). **Sans aucune taille nulle part, pas de
    barre** : c'est ce qui arrive quand la status line n'est pas la nôtre.
  - Avant le 2026-09-30, la barre était rapportée au plus gros contexte de la
    semaine (`context_peak`, retiré).
- **À droite, son statut, pas ses tokens.**
  - `busy` : un statut autre que `idle`, ou un sous-agent qui tourne.
  - **`waiting`** (2.7.0) : elle attend l'utilisateur. Claude Code ≥ 2.1.310
    écrit `status: "waiting"` et `waitingFor`. Ce mot passe avant un
    sous-agent qui tourne.
  - `idle` sinon.
  - Le cumul de tokens par session y a été mis, puis retiré : un chiffre qui
    ne bouge qu'au tour d'une conversation, alors que le statut dit quelle
    session travaille. Ne pas le retenter.
  - Pour déboguer : ce cumul est par conversation (`sessionId`), sans les
    relectures de cache, borné à `KEEP_DAYS` (8).
- **Une ligne `<synthetic>` n'est pas une réponse** (2.9.9) : Claude Code
  l'écrit lui-même après une erreur d'API ou une limite atteinte. Elle mettait
  `<synthetic>` à la place du modèle jusqu'à la réponse suivante.
- **Une réponse est comptée une fois**, partout (Burn, coût, graphe) :
  - Claude Code écrit une ligne par bloc de contenu en répétant `usage`, d'où
    le `message_id == last_id` du scan ;
  - **et une fois quel que soit le nombre de transcripts qui la portent**
    (2.9.8). Une conversation bifurquée (`--fork-session`) commence par une
    copie de l'autre : mêmes identifiants, mêmes heures, autre `sessionId`.
    Recomptée, elle doublait certains blocs et faisait un pic au graphe. De
    même pour un dossier de projet renommé ;
  - chaque minute garde donc la fin des identifiants qu'elle a comptés
    (`IDS`, `ID_TAIL`), et les oublie avec elle. Le contexte et le modèle
    d'une copie sont lus quand même : ce sont ceux de sa conversation.

**Sous une session, une ligne par sous-agent en cours, et par shell vivant
depuis 3 s** (`└ Explore … busy`).

- Quatre au plus, toutes sessions confondues, puis `└ +N more`. **Une
  session venue après les quatre garde une ligne à elle** (2.9.1).
- Lu toutes les `TASK_TTL` (1 s).
- **Un agent est fini** quand son `.meta.json` dit `finished`,
  `stoppedByUser` ou `sweptByStop` (`_AGENT_DONE`, 2.9.1, lu dans le binaire
  2.1.330).
  - **Arrêté par Claude lui-même (TaskStop), son meta ne dit rien** : c'est
    la dernière ligne de son transcript qui le dit, `[Request interrupted by
    user…` (`_INTERRUPTED`, 2.9.8). Avant, il restait `busy` dix minutes, et
    sa session avec lui.
  - **Réveillé par SendMessage**, il perd `finished` et reçoit une ligne
    `user` après son dernier mot : il travaille, même si sa réponse tarde
    (2.9.8 ; avant, pas de ligne jusque-là).
  - Sa lecture est en cache sur le transcript **et** sur le meta.
  - Les replis : la dernière ligne `assistant` en `stop_reason: end_turn`,
    puis `AGENT_STALE_SECONDS` (10 min) de silence.
  - Vus sur des agents vivants avec 2.1.358 : fini, réveillé, arrêté par
    Claude. `stoppedByUser` et `sweptByStop` n'ont été lus que dans le
    binaire.
  - Sa barre : son contexte, rapporté à la fenêtre de **sa session**.
- **Un shell** n'est compté que s'il porte le wrapper de l'outil Bash
  (`sh -c '… eval '<commande>' …'`) : ni les serveurs MCP ni les hooks.
  - **Une commande d'un seul mot y est sans apostrophes** (`eval make <
    /dev/null && pwd -P >| …`, 2.9.9, `_BARE_EVAL`) : elle n'avait pas de
    ligne.
  - Il doit vivre depuis 3 s. Arrière-plan et premier plan ne se distinguent
    pas : Claude Code donne `/dev/null` à toute commande qui ne lit rien.
  - **Il est nommé par le programme qu'il fait tourner** (2.8.1,
    `_running_label`) :
    - un script par son nom (`└ lancer.sh`) ;
    - `python3 -m pytest` devient `pytest` ;
    - un enveloppeur (`timeout`, `nice`, `env`, `rtk`) par ce qu'il lance ;
    - un sous-shell forké est traversé, comme un shell qui reçoit son code
      (`bash -c '…'`). Jusqu'à 2.9.8, le premier ne l'était qu'au banc, et la
      ligne disait `bash -c source /…` ;
    - à défaut, le texte de la commande sans `cd …`, sans `NOM=valeur` ni
      chemin absolu (`_script_label`).
  - Sa barre : le cpu de tout son arbre, en % d'un cœur (`--%` la première
    seconde).
- Un agent qui tourne compte comme du travail pour `nudge_quota` : il dépense
  pendant que sa session dit `idle`. Un shell, non.
- **Les tokens des sous-agents sont comptés** dans Burn, le bloc et le
  graphe. Ils vivent dans `projects/*/<session>/subagents/`, avec
  `isSidechain: true` et le `sessionId` du parent. Leurs tokens vont à la
  session, **jamais leur contexte ni leur modèle**.

**Le coût est celui que Claude Code calcule** (2.9.2, `_reading`,
`_block_cost`).

- `PRICING` est son catalogue de 2.1.330, plus les modèles 5.6 pris sur la
  page officielle (2.9.6) : entrée, sortie, écriture de cache
  à 5 min et à 1 h, relecture, et une table rapide à part.
- Claude Code écrit son cache **à 1 h**, au double de l'entrée.
- L'inférence US compte ×1,1, la recherche web 0,01 $.
- **Un nouveau modèle se paie ici** : l'ajouter à `PRICING`, et monter
  `STATE_VERSION` (13) pour tout recompter. Oublié, il est chiffré au tarif
  par défaut (5 $ / 25 $).
- **Revérifié le 2026-12-25** : chaque taux (entrée, sortie, deux écritures,
  relecture, rapide, Haiku 5.5 long) est celui de la page officielle
  `platform.claude.com/docs/en/about-claude/pricing`, que le serveur de
  documentation Claude sert. Elle ne liste plus Claude 3, ni le mode rapide
  d'Opus 4.6 à 4.8.
- Le catalogue du binaire n'est plus lisible par `grep`. Deux recoupements
  restent : les noms de modèles y sont (`strings`), et Claude Code écrit le
  coût de la dernière session de chaque projet dans `~/.claude.json`
  (`lastModelUsage`, `costUSD`).

**Les appels à l'advisor comptent** (2.9.2).

- Leur `advisor_message`, dans `usage.iterations`, porte ses tokens et son
  modèle.
- Ils sont ajoutés aux comptes (Burn, bloc, graphe, session), et chiffrés au
  tarif de leur modèle.
- **Choix confirmé le 2026-11-22** (« garde les tokens de l'advisor dans
  Burn ») : Burn en paraît beaucoup plus haut, et chaque appel fait un pic.
  Ne pas les retirer sans qu'on le demande.

**Le gain rtk** (2.6.0), dans la bordure du bas du cadre claude, en vue
boxes : `claude ─ opus-5-5 ─ high ─ rtk saved 1.1k tokens (3.6%)`.

- Il est lu dans `history.db` de rtk, en lecture seule (`mode=ro`, délai
  0,1 s), **jamais en lançant `rtk`**.
- La base est cherchée dans cet ordre : `RTK_DB_PATH`, puis `database_path`
  de son `config.toml`, puis son dossier de données.
- Les totaux sont ceux de `rtk gain`, au token près :
  - les sorties au-delà de `RTK_OVERSIZED` (7500 tokens) sont écartées,
    chiffre déduit du « ~30k-char agent cap » ;
  - `SUM(MAX(saved_tokens, 0))`.
- Il n'est interrogé que si la base ou son `-wal` change, au plus toutes les
  `RTK_TTL` (2 s).
- **Il est sommé par tranches de `RTK_CHUNK` (1024) rowids** (2.8.1) :
  0,3 ms quelle que soit la taille.
  - `MIN` et `MAX` de rowid en deux sous-requêtes.
  - Tout est recompté si la table recule, et toutes les `RTK_RECOUNT`
    (10 min).
- Il est compté dans la largeur minimale : 108 à 113 colonnes au lieu de 88,
  soit un texte ~22 % plus petit dans la tuile. Gardé : la place a été
  demandée.
- Sans rtk, rien.
- **Vérifié le 2026-12-20 avec rtk 1.4.0** : même schéma `commands`, et les
  totaux de `rtk gain -f json` au token près.

### Le menu, l'icône, la coche, le hook

**L'entrée de menu** : `org.totorock.batmonitor.desktop`.

- **Nommée comme l'identifiant GTK** : KWin cherche le raccourci par
  `desktopFileName` pour l'icône de la barre de titre et de la barre des
  tâches. `install.sh` efface l'ancien `batmonitor.desktop`.
- `Exec` en chemin absolu (`@BIN@`), qui lance **`batmonitor-open --free`**
  (le même claim que le hook).
- `StartupNotify=false` : sinon, le curseur tourne 25 s.
- `StartupWMClass=org.totorock.batmonitor`.
- `Categories=System;Monitor;` : une seule catégorie principale.
- La fenêtre annonce aussi son icône (`set_default_icon_name`).

**L'icône** : la chauve-souris blanche, sans fond.

- Elle est faite pour un bureau sombre (Breeze Dark) ; un thème clair est
  l'endroit où regarder si elle se perd un jour.
- Pour changer l'image : remplacer `source.png`, lancer `python3
  src/icons/make_icons.py` (Pillow), puis réinstaller. Vérifié le
  2026-11-29 : le script reproduit les dix PNG au pixel près.
- Plasma garde les icônes en mémoire, par nom : `install.sh` émet donc
  `org.kde.KIconLoader.iconChanged` sur `/KIconLoader`.
- `uninstall.sh` ne retire que nos fichiers.
- **L'icône du bureau n'est pas posée par défaut** (`--desktop-icon`) :
  écrire sur le bureau de quelqu'un n'est pas une décision d'installateur.

**La coche « open with claude »** (2.9.0, « rends l'ouverture de la fenêtre
facultative »).

- Elle est dans la bordure du bas du cadre extérieur, à droite, et finit
  dans la colonne de l'heure (`box._foot`, `box.open_toggle`). En vue graph,
  seulement si la fenêtre a déjà la place.
- Un clic la bascule : `Gtk.GestureClick` sur le label, qui ne réclame la
  pression que sur la coche. Ailleurs, la pression va au `WindowHandle`, et
  la fenêtre se traîne.
- Le pointeur devient une main au survol. La position est demandée à la mise
  en page (`MarkedLabel.toggle_rect`), et les espaces y sont insécables.
- Elle est gardée dans `window.json` ; absente, elle vaut cochée. Le journal
  la dit.
- `batmonitor-open` la lit en premier :
  - décochée, le hook ne fait rien ;
  - `--free` ouvre toujours ;
  - `--always` ouvre ancrée quoi qu'elle dise (c'est ce qu'emploie
    `install.sh`).
- `☑` et `☐` seulement si la police les dessine à la largeur d'une cellule
  (`Window._tick_marks`, mesuré contre `M`) ; `[x]` et `[ ]` sinon.
- `box.OPEN_WITH_CLAUDE = None` (hors fenêtre) ne dessine rien.
- Un double-clic bascule deux fois : laissé.

**Le hook n'ouvre que pour un claude qui démarre** (2.9.2).

- SessionStart se déclenche aussi sur `/clear` et sur chaque compaction, et
  rouvrait une fenêtre fermée à la main.
- `batmonitor-open` lit le `source` du JSON du hook (`startup`, `resume`,
  `clear`, `compact`, `fork`). Il ne fait rien pour `clear` et `compact`
  (`NOT_A_START`).
- Jamais bloquant : rien n'est lu d'un terminal, 0,5 s au plus sur un tube
  muet, et une entrée illisible ouvre la fenêtre.
- Pas de `matcher` dans `settings.json`.

**Comment le hook trouve sa Konsole.**

- Il remonte `/proc` (hook → claude → shell → Konsole), et lance la fenêtre
  avec ce pid dans son titre (`batmonitor #110967`).
- Le script KWin trouve la Konsole qui possède ce pid. Si un même processus
  en a plusieurs, c'est la fenêtre active.
- Hors Konsole (pas de `KONSOLE_DBUS_*`), il ne fait rien et ne dit rien.

## Vérifier une modification

```sh
tests/check.sh                       # syntaxe, métadonnées KWin, installation (52), banc KWin (98), banc fenêtre (386), shellcheck
bash tests/check_windows.sh          # sous Windows : banc fenêtre (352), compilation, banc Windows et programme (64)
BENCH_OUT=<fichier> tests/check.sh   # garde les lignes du banc de fenêtre, chaque ok avec ce qu'il a lu
./install.sh                         # idempotent, vérifie KWin
```

**`check.sh`.**

- Il sort en erreur à la moindre FAIL. Un outil absent donne `skip`, jamais
  `ok`.
- Il pose `PYTHONDONTWRITEBYTECODE` : aucun `__pycache__` dans les sources.
- Il cherche `shellcheck` aussi dans `/home/linuxbrew/.linuxbrew/bin`, car
  Homebrew n'est pas dans le `PATH` d'un shell non de connexion.
- Un banc qui meurt avant son compte rendu est montré avec son code de
  sortie et ses dernières lignes.
- **`status=$?` vient juste après l'appel du banc, rien entre les deux** :
  un test glissé entre les deux a déjà inversé tous les verdicts.
- Toute modification de `check.sh` se vérifie dans les deux sens : un cas
  faux injecté dans une copie doit sortir en FAIL.

**La CI** (`.github/workflows/check.yml`, 2.9.9) lance ce même script sur
Ubuntu 24.04 et 26.04, à chaque PR et à chaque push sur `main`. Tout y est
installé : un `skip` y est un échec. Elle ne remplace pas le bureau de
référence : ni GPU, ni Konsole, ni vrai Claude Code.

**Sous Windows, `check_windows.sh`** se lance dans le terminal UCRT64 de
[MSYS2](https://www.msys2.org), avec les paquets que nomme `src/windows/build.sh`.

- Les fenêtres s'ouvrent sur un bureau à elles, que personne ne voit
  (`hidden.py`, `CreateDesktopW`).
- `window_harness.py` y joue tout sauf ce qui demande `/proc`, bash ou D-Bus.
  `windows_harness.py` joue le reste, puis le programme compilé, copié dans un
  dossier avec une espace et un accent, avec un `PATH` réduit à Windows.

**Le banc KWin (`kwin_harness.py`) demande PySide6.**

- Il tourne dans `QJSEngine`, le moteur de KWin, avec `workspace`, `KWin` et
  les signaux d'une fenêtre en faux objets.
- Il joue l'ancrage, le glisser, le voisin pavé, les fermetures et
  `SetCovered`. C'est lui qui a trouvé la fuite de `giveBack`.
- **Sur Bazzite, PySide6 est un paquet superposé** (il est sorti de l'image le
  2026-11-25) : `rpm-ostree install --apply-live python3-pyside6`. S'il
  manque, `check.sh` dit `skip kwin harness (no PySide6)`.
- Sans toucher au système : `python3 -m pip install --target <dossier>
  PySide6-Essentials`, puis `PYTHONPATH=<dossier> tests/check.sh` (vérifié
  avec 6.12.0).
- Sans `node`, `kwin script syntax` est `skip` ; le banc compile le script de
  toute façon.

**Le banc de fenêtre (`window_harness.py`) ouvre une vraie fenêtre une
seconde.** Zoom, opacité et ajustement sont de l'arithmétique sur la taille
que GTK accorde, et GTK n'en a une qu'une fois la fenêtre affichée.

- **Il l'ouvre sur un écran à lui** : `check.sh` lance un `kwin_wayland
  --virtual` imbriqué, par `dbus-run-session` sur un bus privé, avec son
  propre `XDG_CONFIG_HOME`. Si `kwin_wayland` manque, c'est l'écran courant.
- Deux pièges, payés :
  - **le bus privé n'active rien** : `bus.conf` sans
    `<standard_session_servicedirs/>`. Sinon, GTK y démarre les portails,
    qui démarrent `ksecretd`, et ils survivent au bus ;
  - **`env -u WAYLAND_DISPLAY -u DISPLAY` vient avant `dbus-run-session`**,
    pas après.
- Il détourne `XDG_STATE_HOME` et `XDG_CONFIG_HOME`, recopie le cache de
  quota et neutralise `refresh_quota_async`.
- Il **n'envoie aucune notification** (`Window._notify` remplacé). Tout
  essai qui ouvre une fenêtre jetable doit faire de même ; c'est aussi la
  façon de l'ouvrir.
- Il échoue s'il n'a jamais eu de fenêtre.
- Ce qu'il ne vérifie pas : l'acheminement d'un vrai clic à travers le
  `WindowHandle` (GTK 4 ne synthétise pas de pointeur).

**`install_test.sh`.**

- Il installe et désinstalle dans un `HOME` jetable, sous `env -i`, avec un
  `settings.json` retors : lien, mode privé, hook d'un autre, accent,
  `{"hooks": null}`, status line d'un autre.
- **Un changement d'installateur se vérifie en comptant les coredumps** de
  `plasmashell`, avant et après :
  `coredumpctl list --since -24h | grep -c plasmashell`. Avant 2.4.1, chaque
  essai sans écran en laissait un.
- `QT_QPA_PLATFORM=offscreen` n'est pas la solution : `plasmashell` y fait un
  segfault.

**Le rendu se lit sans capture d'écran.** Recopier `claude-quota.json` dans
le dossier temporaire pour voir Session et Week. La signature est
`build(cols=0, view='graph', rows=0)`.

```sh
XDG_STATE_HOME=$(mktemp -d) python3 -c "
import sys, re, html; sys.path.insert(0, 'src/lib')
import claude_usage; claude_usage.DAEMON = True
claude_usage.refresh_quota_async = lambda *a, **k: None
import box
rows, cols, n = box.build(0, 'boxes')
print('\n'.join(html.unescape(re.sub('<[^>]+>', '', r)).replace(' ', ' ') for r in rows))"
```

**Le vrai Claude Code se joue hors ligne** (2.9.8). Les bancs jouent ce qu'on
sait de ses fichiers ; ceci montre ce qu'il écrit. C'est ce qui a trouvé la
barre de contexte et les agents réveillés ou arrêtés.

- `bwrap --unshare-all` : pas de réseau, un `HOME` jetable où batmonitor est
  installé (`install.sh --no-apply`), le binaire `claude` en lecture seule.
- Dedans, un petit serveur sur `127.0.0.1` répond à `/v1/messages` en SSE, avec
  les `usage` et les appels d'outils qu'on veut. `ANTHROPIC_BASE_URL` le
  désigne ; la clé est inventée, et approuvée dans `~/.claude.json`.
- `claude` tourne dans un `pty`. On compare ce qu'il passe à sa status line et
  ce que rend `frame.extra_stats(collect())`.
- À jouer : une réponse, un shell, un agent (fini, réveillé, arrêté), une
  autorisation, `/compact`, `/clear`, `--resume … --fork-session`.
- Ces fichiers d'essai n'ont pas été gardés dans le projet.

**La dégradation.** Neutraliser une lecture (`read_gpu_info`,
`read_cpu_info` ou `read_meminfo`, remplacée par une fonction qui lève) : la
frame doit sortir **entière**, privée de la seule partie concernée, et la
raison doit apparaître **une fois** dans `window.log`.

**Le journal** est le seul endroit où une fenêtre qui démarre mal laisse une
trace.

- Il dit `started (2.10.0)` à l'ouverture.
- `stopped (0): window closed` pour le bouton, alt-F4 ou la barre des tâches
  (tout `close-request`).
- `stopped (0): SIGTERM` pour `kill`, `install.sh` ou `uninstall.sh`.
- **Un `started` sans `stopped` veut dire un crash**, et seulement ça.
  `SIGTERM` arrête la boucle GTK (`_signal_add`). Le repli
  `GLib.unix_signal_add` n'est pas du code mort : Ubuntu 24.04 et 25.10 ont
  un `GLibUnix` sans `signal_add`.

## Partager, archiver

`./package.sh [dossier]` produit `batmonitor-<version>.zip` + `.sha256`
(dans `dist/` par défaut ; nommé par la version depuis 2.3.1).

- Le contenu est nommé un par un : `install.sh`, `uninstall.sh`,
  `package.sh`, `README.md`, `LICENSE`, `docs/`, `src/`, `tests/`. Ni
  `__pycache__`, ni `.pyc`, ni fichiers cachés, ni état.
- Le zip est écrit par `zipfile` de Python : entrées triées, une seule date,
  modes unix gardés, scripts forcés exécutables.
- Avant de donner une archive, l'essayer :
  - `unzip` dans un dossier vide ;
  - `diff -rq` avec les sources ;
  - aucun `.pyc` ;
  - `tests/check.sh` lancé depuis la copie.

**Pour Windows**, `bash src/windows/build.sh` (MSYS2, UCRT64) produit
`dist/batmonitor-<version>-windows.zip` + `.sha256`, avec les licences de ce qu'il
embarque. La CI le compile aussi et le garde en artefact.

## Versions

Une version qui se livre monte `VERSION` (dans `src/bin/batmonitor` ; lu par
`install.sh` et `package.sh`, affiché par `--version` et dans la ligne
`started`) et ajoute ici sa ligne ; une fois commitée, elle prend son étiquette
git (`v2.9.6` est la première) et sa release GitHub, avec l'archive de
`package.sh`. Avant 1.0.2, rien n'était numéroté ; 1.0.0
et 1.0.1 sont les archives du 2026-09-22 et du 2026-09-28, numérotées après
coup.

| version | date | ce qui a changé |
|---|---|---|
| **2.10.0** | 2026-12-26 | Version Windows portable (Windows 10 et 11, `batmonitor.exe`) : mêmes vues, mêmes réglages, une fenêtre libre. Banc de fenêtre joué sous Windows aussi, banc propre à Windows, CI Windows. Sous Linux, là où le bureau ne dessine pas la barre de titre (GNOME), le bas du cadre n'est plus coupé. Un fichier écrit deux fois dans un même battement d'horloge est relu (fenêtre 381 → 386). |
| 2.9.9 | 2026-12-26 | Revue technique. Une erreur d'API ne met plus `<synthetic>` à la place du modèle. Une session au repos ne ramène plus Session et Week à ses vieux chiffres (status line de batmonitor). Une commande d'un seul mot (`make`) a sa ligne de shell. Un état impossible à écrire reste en mémoire au lieu de tout faire relire à chaque frame. `install.sh` va au bout quand `settings.json` est illisible, et rouvre la fenêtre. Première CI, sur Ubuntu 24.04 et 26.04, qui a trouvé deux défauts de plus, sur Ubuntu : sans police qui ait le braille, les graphes sont en blocs au lieu de déborder, et le dessin ne dépasse plus la fenêtre avec GTK 4.14. Vérifié avec Claude Code 2.1.358 et KWin 6.8.4 (installation 45 → 52, fenêtre 361 → 381). |
| 2.9.8 | 2026-12-25 | Revue totale, avec le vrai Claude Code joué hors ligne. Une réponse copiée dans un autre transcript (conversation bifurquée) n'est plus comptée deux fois : Burn, coût et graphe étaient trop hauts (`STATE_VERSION` 13). La barre d'une session redit le pourcentage de Claude Code, rapporté depuis 2.1.336 à la fenêtre d'auto-compactage. Un agent réveillé a sa ligne aussitôt ; un agent arrêté par Claude ne reste plus `busy` dix minutes. Les shells à sous-shell sont nommés. La molette zoome d'un cran par cran. Disques aux noms inhabituels, prix des identifiants datés d'Opus 4 et Sonnet 4. Vérifié avec Claude Code 2.1.358 et KWin 6.8.4 (installation 43 → 45, fenêtre 335 → 361). |
| 2.9.7 | 2026-12-24 | Le zoom part de ce qui est dessiné. Dans une fenêtre rétrécie à la main, `Ctrl -` agrandissait le texte et `Ctrl +` défaisait le redimensionnement ; sous une Konsole, il fallait défaire un par un les crans que la largeur avait refusés (331 → 335). |
| 2.9.6 | 2026-12-23 | Revue totale, et premier dépôt git. Opus 5.6 et Sonnet 5.6 dans les prix (`STATE_VERSION` 12). Une horloge qui recule ne fige plus la fenêtre. Le jeton ne suit plus une redirection. Un `sessionId` d'une autre forme n'est plus recompté à chaque frame. Vérifié avec Claude Code 2.1.357 (313 → 331). |
| 2.9.5 | 2026-12-20 | Revue totale. Un jeton Claude expiré se dit une fois au journal (il empêchait tout rafraîchissement du quota sans laisser de trace). `uninstall.sh` passe shellcheck 0.12 (SC2115). Le zoom gardé dans `window.json` est arrondi au millième. Vérifié avec Claude Code 2.1.353, KWin 6.8.4, rtk 1.4.0 (307 → 313). |
| 2.9.4 | 2026-11-29 | Revue totale et ménage. Un seul document, où sont fondus README, CHANGELOG, HISTORIQUE et CLAUDE.md. `package.sh` l'embarque toujours ; `--with-notes` retiré. Code mort retiré : `box.to_pango`, `frame._HW_NEW`, `render.Line.runs`. Bancs 43 / 98 / 307. |
| 2.9.3 | 2026-11-28 | Un disque qui ne répond plus ne gèle plus la fenêtre (disques sur des fils). Le banc de fenêtre imprime au fil de l'eau (297 → 307). Vérifié avec Claude Code 2.1.332 et KWin 6.8.3. |
| 2.9.2 | 2026-11-22 | Coût compté comme Claude Code 2.1.330 (son catalogue, le cache à 1 h). Appels à l'advisor comptés. Contexte lu sur le dernier tour. Le hook n'ouvre plus rien sur `/clear` ni sur une compaction (254 → 297). |
| 2.9.1 | 2026-11-21 | Agent arrêté lu dans son `.meta.json`. Aucune ligne de tâche perdue après le plafond. Une fenêtre sans reset vaut zéro dans l'en-tête aussi. `uninstall.sh` dit ce qu'il retire. `first step` au journal (239 → 254 ; installation 38 → 43). |
| 2.9.0 | 2026-11-10 | La coche `☑ open with claude`. `batmonitor-open --always`. `BENCH_OUT` (208 → 239). |
| 2.8.1 | 2026-11-09 | Gain rtk sommé par tranches. Une ligne shell nommée par son programme. Nom de projet coupé avec `…` (188 → 208). |
| 2.8.0 | 2026-10-26 | Burn et le carré `burn` disent les tokens du bloc en milliers, et leur coût au tarif de l'API. Modèles 5.5 dans les prix (`STATE_VERSION` 10). |
| 2.7.0 | 2026-10-26 | Toutes les sessions ont leur ligne. `waiting`. Gain rtk planché à zéro par commande. |
| 2.6.1 | 2026-10-25 | Un fichier de session ou d'agent inattendu ne vide plus le cadre. Une faute qui dure dite une fois. Session reconnue au programme lancé. Verrou rendu si l'enfant ne part pas. |
| 2.6.0 | 2026-10-25 | Le gain rtk dans la bordure du cadre claude. |
| 2.5.2 | 2026-10-20 | La ligne `stopped` dit ce qui a arrêté la fenêtre. Taille de contexte empruntée tenue derrière le mtime. Le banc de fenêtre sur un KWin virtuel imbriqué. |
| 2.5.1 | 2026-10-19 | Le gras des bordures : deux tiers de la mise en page Pango en moins. |
| 2.5.0 | 2026-10-16 | Une boîte recouverte ralentit (`SetCovered`). |
| 2.4.2 | 2026-10-16 | Le prêt de la Konsole compté une fois. Une Konsole pavée qu'on glisse garde sa taille. Une fenêtre invisible n'est pas un voisin. L'installateur rouvre libre une boîte décrochée. Transcripts dormants. Banc sans notifications. |
| 2.4.1 | 2026-10-16 | Glisser la Konsole emporte la boîte. Plus de tremblement (zone d'aimantation). Plus de coredump de `plasmashell` sans écran. |
| 2.4.0 | 2026-10-16 | Les informations remplissent la fenêtre ; budget de 240 × 60 cellules. |
| 2.3.2 | 2026-10-16 | Ancrage au-dessus d'une fenêtre maximisée. Ouverture à une cellule de 14. |
| 2.3.1 | 2026-10-03 | Carrés repris proprement après une fenêtre cachée. Archive nommée par la version. |
| 2.3.0 | 2026-10-01 | La status line affiche `context N%`. |
| 2.2.0 | 2026-10-01 | Le carré net. |
| 2.1.1 | 2026-10-01 | La ligne ram dit l'utilisé. |
| 2.1.0 | 2026-10-01 | Les carrés machine animés. |
| 2.0.1 | 2026-10-01 | Une cadence par vue (boxes et system à 200 ms). Carrés vidés à la bascule. Petits correctifs. |
| 2.0.0 | 2026-09-30 | Renommé Batmonitor. Vue boxes par défaut. % utilisé pour la ram et les disques. |
| 1.1.0 | 2026-09-30 | Les vues boxes et system. Le cadre commun. L'uptime. `Reset`. |
| 1.0.2 | 2026-09-30 | La status line (Session et Week sans requête). Barre de session = part du contexte. Un numéro de version. Une minute partout. |
| 1.0.1 | 2026-09-28 | Lignes de sous-agents et de shells. Tokens des sous-agents. Notifications. `/usage` de Claude Code repris. Icône et chauve-souris. `SIGTERM` propre. −20 à −25 % de processeur. `install_test.sh`. |
| 1.0.0 | 2026-09-22 | Première archive : une fenêtre pour la machine, l'ancrage sous la Konsole, l'entrée de menu, l'indépendance vis-à-vis du projet dont vient le dessin, la portabilité Ubuntu, le back-off du quota. |

## Licence

MIT, voir `LICENSE`. L'image de la chauve-souris (`src/icons/`) n'en fait pas
partie.
