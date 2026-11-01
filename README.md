# Audio Switch Python - Windows 11

Application Python independante de l'extension du depot. Une icone dans la
zone de notification permet d'ouvrir le volume et les sorties audio d'un clic.
Implementation originale, inspiree du principe d'AudioSwitch, sans reprendre son code.

## Utiliser l'executable autonome

Lancer `dist\AudioSwitchPython.exe`. Aucun Python, compte, reseau ou droit
administrateur n'est necessaire. L'application ne montre pas de console.

- **Clic gauche sur l'icone** : afficher le panneau.
- **Curseur** : regler le volume de la sortie Windows par defaut.
- **Muet / Son** : couper ou retablir le son.
- **Clic sur une sortie** : la choisir pour les roles Windows systeme,
  multimedia et communications. Le volume propre a cette sortie est conserve.
- **Clic ailleurs ou Echap** : fermer le panneau sans quitter l'application.
- **Clic droit** : lancement automatique, journal ou quitter.
- Relancer l'executable ouvre le panneau de l'instance existante.

Sous Windows 11, l'icone peut initialement etre cachee dans le menu **^**.
La faire glisser pres de l'horloge, ou l'activer dans **Parametres >
Personnalisation > Barre des taches > Autres icones de la barre d'etat systeme**.
Une application ne peut pas imposer cette visibilite a Windows.

Les branchements, changements de volume et changements de sortie externes
sont actualises toutes les 700 ms lorsque le panneau est ouvert.
Seules les sorties actives sont listees, pas les microphones.
Les applications qui imposent leur propre sortie peuvent ignorer la sortie
Windows par defaut : modifier alors leurs parametres audio.

## Commutation automatique Arctis 7

Active par defaut, desactivable via **clic droit > Auto : casque Arctis 7 sans fil**.
Compatible avec l'Arctis 7 original et edition 2019 (USB `1038:1260` / `1038:12ad`).
Le recepteur USB restant toujours actif, l'application interroge sa liaison
sans fil via HID, et non la simple presence de la sortie audio Windows.
SteelSeries GG peut rester ouvert ; la lecture a ete verifiee avec GG actif.
Les identifiants et la requete batterie sont documentes par
[HeadsetControl](https://github.com/Sapd/HeadsetControl/blob/master/lib/devices/steelseries_arctis_7.hpp).

- Casque allume/connecte : selection de **Arctis 7 Game**.
- Casque eteint, hors de portee ou recepteur debranche : restauration des
  sorties precedentes, separement pour systeme, multimedia et communications.
- Deux lectures consecutives confirment l'etat (environ 2 a 4 secondes).
- L'icone de notification montre une enceinte casque eteint et un casque
  lorsqu'il est connecte, meme panneau ouvert ou commutation automatique desactivee.
  Une croix indique le mode muet ; une erreur de lecture conserve le dernier etat connu.
- Une erreur USB ou un timeout est affiche et **ne signifie pas casque eteint**.
- Les changements manuels effectues pendant que le casque est allume sont
  respectes : seuls les roles encore diriges vers le casque sont restaures.
- Desactiver l'option ou quitter restaure aussi les sorties precedentes.

La requete lit la batterie : une reponse valide de 0 indique une absence de
liaison et 1-100 indique le casque connecte. Elle ne modifie ni firmware,
egaliseur ni parametres du casque. Detection verifiee sur le recepteur
2019 : 0 eteint, 51 connecte. Le polling tourne dans un thread separe pour
ne pas bloquer le panneau.
Le cycle reel allumage/extinction a aussi ete verifie avec restauration
exacte des trois sorties Windows et GG ouvert.

La sauvegarde `%LOCALAPPDATA%\AudioSwitchPython\automation.ini` conserve
l'activation et les sorties initiales, y compris apres un redemarrage imprevu.
Si l'application est lancee alors que le casque est deja la sortie par defaut
sans sauvegarde prealable, elle ne peut pas deviner une ancienne sortie.
Si une sortie initiale est debranchee, la restauration signale une erreur et
reessaie lorsque cette sortie redevient disponible.

Verification de la liaison uniquement, sans changer le son :

```powershell
.\.venv\Scripts\python.exe .\app.py --headset-test
.\dist\AudioSwitchPython.exe --headset-test
```

Le .exe enregistre le resultat dans
`%LOCALAPPDATA%\AudioSwitchPython\headset-test.json`.

## Lancer depuis Python

Windows 11 x64, Python **3.12** recommande (3.15 n'est pas la cible de compilation).
Depuis ce dossier, dans PowerShell :

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\run.ps1
```

Si PowerShell bloque les scripts locaux, lancer directement :

```powershell
.\.venv\Scripts\pythonw.exe .\app.py
```

## Construire un fichier .exe

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-build.txt
.\build.ps1
```

Si les scripts PowerShell sont bloques, utiliser les commandes equivalentes :

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean --onefile --windowed --name AudioSwitchPython --collect-submodules pycaw --collect-submodules comtypes app.py
```

Resultat : `dist\AudioSwitchPython.exe`, un fichier unique contenant Python,
Qt et les dependances audio. Le premier lancement peut prendre quelques secondes
pour extraire ces dependances. Un executable non signe peut declencher SmartScreen ;
verifier sa provenance avant de l'autoriser.

## Verification

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe .\app.py --smoke-test
.\dist\AudioSwitchPython.exe --smoke-test
```

Le smoke test lit les vrais peripheriques et ouvre puis ferme le panneau sans
changer le volume ni la sortie. Son resultat est enregistre dans
`%LOCALAPPDATA%\AudioSwitchPython\smoke-test.json` (utile avec le .exe sans console).
Les tests unitaires utilisent un controleur simule et ne modifient pas le son.

Les erreurs sont affichees dans le panneau ou une notification et journalisees
dans `%LOCALAPPDATA%\AudioSwitchPython\audio-switch.log` (rotation limitee).
Il n'y a pas de telemetrie ou de recherche de mises a jour.
Le lancement automatique est **desactive par defaut** et utilise uniquement la
cle utilisateur `HKCU\Software\Microsoft\Windows\CurrentVersion\Run`.
Si l'executable est deplace, desactiver puis reactiver cette option depuis
son nouvel emplacement. Avant suppression, desactiver cette option et quitter.

Dependances : PySide6 Essentials (Qt), pycaw/comtypes (Windows Core Audio), hidapi (USB HID),
PyInstaller pour la compilation. La selection de sortie utilise PolicyConfig,
une interface Windows non documentee exposee par pycaw ; elle est verifiee apres
le changement, mais une future version de Windows pourrait la modifier.
Licence du projet : GPL-3.0, voir [LICENSE](LICENSE).
