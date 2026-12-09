# Job Bot · Île-de-France

Vous trouvez une annonce intéressante et vous voulez vous rappeler pourquoi, quand vous avez postulé et qui relancer. Job Bot réunit ces informations sur votre ordinateur. Vous cherchez vous-même les offres sur LinkedIn, HelloWork, Welcome to the Jungle (WTTJ) ou ailleurs. Vous ajoutez ensuite leur contenu dans Job Bot. L’application classe les offres et suit vos démarches. La collecte automatique, l’envoi des candidatures et l’envoi d’e-mails de relance sont désactivés dans cette édition.

La recherche couvre Paris et les départements **75, 77, 78, 91, 92, 93, 94 et 95**. Le métier est libre. **Data Analyst** est un exemple que vous pouvez remplacer dès la première ouverture.

## Première installation sous Windows

### 1. Accepter l’invitation au dépôt privé

Un *dépôt* est le dossier du projet hébergé sur GitHub. Son propriétaire doit vous inviter pour que vous puissiez le voir.

1. Ouvrez l’e-mail d’invitation de GitHub à **MathMartin99/job-bot-idf**. Regardez dans les courriers indésirables si nécessaire.
2. Connectez-vous à GitHub avec votre compte. Si vous débutez, [créez un compte GitHub](https://docs.github.com/fr/account-and-profile/how-tos/account-management/creating-an-account-on-github) avec l’adresse invitée, puis validez le message de vérification. Si vous avez déjà un compte sous une autre adresse, ouvrez **Settings → Emails**, ajoutez l’adresse invitée et confirmez-la avec le lien reçu.
3. Revenez au message d’invitation, ouvrez **View invitation** (« Voir l’invitation »), puis **Accept invitation** (« Accepter »). Ouvrez le dépôt. Si vous voyez la liste des fichiers et ce guide en dessous, votre accès est prêt. [Ouvrir le dépôt privé](https://github.com/MathMartin99/job-bot-idf)

### 2. Installer les outils et ouvrir PowerShell

Il vous faut une connexion Internet pour l’installation, un navigateur tel qu’Edge ou Firefox, **Git** pour copier le projet et **Python 3.11** pour le faire fonctionner. VS Code, Claude Code et Codex sont facultatifs. Les outils de collecte et de test ne servent pas à l’installation courante.

- Installez **Git for Windows** avec les options proposées, dont **Git Credential Manager**, qui gère la connexion à GitHub. [Télécharger Git pour Windows](https://git-scm.com/install/windows)
- Si Python 3.11 est absent, ouvrez la page officielle ci-dessous. Dans **Files**, choisissez l’installateur Windows correspondant à votre ordinateur, généralement **Windows installer (64-bit)**. Lancez-le, conservez le lanceur **py** proposé et terminez l’installation. [Télécharger Python 3.11.9 pour Windows, version testée](https://www.python.org/downloads/release/python-3119/)
- Ouvrez le menu **Démarrer**, tapez **PowerShell** et ouvrez **Windows PowerShell**. Une fenêtre normale suffit. Copiez chaque ligne ci-dessous, appuyez sur **Entrée** et attendez que l’invite réapparaisse avant la ligne suivante.

```powershell
git --version
py -3.11 --version
```

Vous devez voir une version de Git, puis **Python 3.11** suivi d’un autre numéro. Si l’une des commandes échoue, consultez le dépannage en bas de ce guide.

### 3. Copier le projet sur votre ordinateur

Pour retrouver facilement Job Bot, ce guide le place dans votre dossier personnel Windows. La première commande ouvre ce dossier, la deuxième y crée une copie nommée **job-bot-idf**. C’est ce que Git appelle *cloner*. Vous pouvez aussi choisir un autre dossier dans l’Explorateur, taper **powershell** dans sa barre d’adresse et appuyer sur **Entrée**. Dans ce cas, commencez à la deuxième ligne et retenez le dossier choisi.

```powershell
cd ~
git clone https://github.com/MathMartin99/job-bot-idf.git
cd job-bot-idf
Get-Item README.md, web_ui.py
```

Au premier clonage, Git Credential Manager peut ouvrir le navigateur. Connectez-vous avec **le compte qui a accepté l’invitation**, confirmez la connexion Git et la double authentification si elle est demandée, puis revenez dans PowerShell. Si le terminal réclame directement votre mot de passe GitHub, annulez avec **Ctrl+C** et suivez le dépannage. GitHub utilise la validation dans le navigateur pour ce parcours.

Attendez la fin du clonage avant de taper `cd job-bot-idf`. Cette commande entre dans le projet. La dernière affiche les deux fichiers attendus.

### 4. Préparer l’application et la démarrer

Dans cette même fenêtre, exécutez les trois lignes dans l’ordre.

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe web_ui.py
```

La première crée **.venv**, un dossier réservé au Python de Job Bot. La deuxième y installe les bibliothèques nécessaires. Ces opérations se font une fois. Les commandes utilisent directement ce Python, sans activation à faire ni langage à apprendre.

La troisième ligne démarre Job Bot. Quand PowerShell affiche **Ouvrez http://127.0.0.1:5000** ou **Running on** suivi de cette adresse, ouvrez-la dans votre navigateur. Vous devez voir **Tableau de bord**, **Mes offres** et **Mon profil**. Cette adresse fonctionne uniquement sur votre ordinateur. Gardez PowerShell ouvert pendant l’utilisation. Pour arrêter, cliquez dans PowerShell et appuyez sur **Ctrl+C**. Vos informations restent enregistrées.

> **Comment ouvrir Job Bot demain ?**
>
> Ouvrez **Démarrer → PowerShell**. Si vous avez suivi le dossier proposé, tapez les deux lignes suivantes, puis ouvrez **http://127.0.0.1:5000**. Si vous avez choisi un autre emplacement, ouvrez PowerShell dans le dossier contenant **web_ui.py** et lancez uniquement la deuxième ligne.
>
> ```powershell
> cd ~\job-bot-idf
> .\.venv\Scripts\python.exe web_ui.py
> ```

## Première utilisation

### Choisir votre métier dans « Mon profil »

1. Dans **Mon profil**, remplacez **Métier principal** et saisissez les **Intitulés équivalents**, un par ligne. Exemples fictifs pour un poste Data Analyst : « Analyste de données » et « Analyste BI ».
2. Indiquez l’expérience **acceptée jusqu’à** un nombre d’années. La tolérance permet de garder les annonces légèrement au-dessus du seuil dans **À vérifier**.
3. Saisissez vos **compétences principales** (par exemple SQL et Excel), puis les **compétences complémentaires**. Dans **Exclusions**, indiquez les mots du titre ou technologies que vous souhaitez éviter. Remplacez les exemples par vos propres critères.
4. Cliquez sur **Enregistrer et vérifier**. Le message confirme la sauvegarde et le recalcul des offres. Revenez ici chaque fois que vos critères changent. Toute la configuration courante se fait dans ce formulaire.

### Ajouter votre première offre

Trouvez une annonce, puis ouvrez **Mes offres → Ajouter une offre**. Saisissez le **titre** et l’**entreprise**. Dans la description, résumez les missions, les compétences et l’expérience demandées en **au moins 80 caractères**, ou copiez les passages que vous avez le droit de réutiliser. Indiquez la **ville et le département**, par exemple Nanterre (92), et ajoutez le **lien** si vous l’avez. Une URL seule ne fournit aucun texte à analyser. Cliquez sur **Ajouter et analyser**.

| Résultat affiché | Comment le lire |
|---|---|
| **Bonne piste** | Le métier et plusieurs compétences principales correspondent. La localisation est confirmée dans la zone. Relisez l’annonce avant de décider. |
| **À vérifier** | Examinez le motif affiché. Un lieu imprécis ou une expérience un peu supérieure à votre seuil peut demander une vérification. |
| **Écartée** | Un critère de votre profil écarte l’offre, par exemple un mot exclu dans le titre ou une expérience trop élevée. |
| **Hors Île-de-France** | Le lieu indiqué est hors zone. Vous retrouverez l’offre dans **Toutes**. |
| **Score** | Le classement additionne des **points** et peut dépasser 100. Il ne s’agit pas d’un pourcentage. Le métier, les compétences reconnues dans le texte, l’expérience et le lieu éclairent la décision. |

### Suivre une candidature, noter et relancer

- Après avoir envoyé votre candidature, choisissez **Postulé** sur la carte de l’offre. **Pas pertinent** permet d’écarter personnellement une piste. Retrouvez-la ensuite dans **Historique** ou **Mes offres → Toutes**. Pour corriger votre choix, ouvrez **Notes et relance → Changer le statut de candidature**, choisissez le nouveau statut et cliquez sur **Enregistrer le statut**.
- Dans **Notes et relance → Mes notes**, écrivez ce que vous souhaitez retenir et cliquez sur **Enregistrer la note**. Vous pouvez la modifier au même endroit, même avant de postuler. **Effacer la note** demande confirmation. La limite est de 5 000 caractères.
- Après **Postulé** ou **Déjà postulé**, choisissez une **Date de relance**, puis **Enregistrer la date**. Le tableau de bord affiche **Mes relances**, en retard, du jour ou à venir. Le jour venu, contactez vous-même la personne, puis cliquez sur **Relance effectuée** dans la fiche. Vous pouvez alors enregistrer une nouvelle échéance. L’application distingue la date prévue du jour de confirmation et autorise une saisie rétrospective avec avertissement.
- Dans **Mes offres**, **Modifier** corrige une annonce et recalcule son classement. **Archiver** suspend sa relance. **Archivées → Restaurer** permet de la retrouver avec son suivi. Dans **Rapports**, **Créer un rapport** conserve le classement actuel des offres à traiter.

## Sauvegarder, restaurer ou mettre à jour

1. **Sauvegarder.** Ouvrez **Paramètres → Ouvrir la maintenance → Télécharger la sauvegarde**. Le fichier ZIP contient votre profil, vos offres, vos décisions, vos notes, vos relances et vos rapports. Gardez-le en lieu privé, par exemple sur un support personnel sécurisé. Une ancienne copie peut encore contenir une note effacée.
2. **Mettre à jour.** Faites ce ZIP **avant** de changer de version pour pouvoir revenir à votre installation actuelle. Arrêtez Job Bot avec **Ctrl+C**. Créez un **nouveau dossier vide** avec l’Explorateur, ouvrez PowerShell dedans et reprenez les étapes 3 et 4 à partir de `git clone`, en gardant l’ancien dossier. Arrêtez le nouveau Job Bot avant la restauration.
3. **Restaurer.** Dans l’Explorateur, faites un clic droit sur **votre ZIP → Extraire tout**. Depuis le dossier extrait, copiez le dossier **app\data** vers **app** dans la nouvelle installation. Copiez **app\config\candidate_profile.yaml** vers **app\config**, ainsi que le dossier **backups** s’il existe au même endroit. Acceptez le remplacement dans la nouvelle installation vierge. Gardez le modèle **candidate_profile.example.yaml** fourni avec la nouvelle version.
4. Redémarrez depuis le **nouveau dossier** et vérifiez une offre, son statut, sa note et sa relance dans **Historique**. Gardez l’ancienne installation et le ZIP jusqu’à cette vérification. Pour revenir à une version antérieure, utilisez sa sauvegarde d’avant mise à jour. Certaines versions anciennes ne peuvent pas lire les carnets contenant les nouvelles dates de confirmation.

## Dépannage

| Ce que vous voyez | Que faire |
|---|---|
| « git » ou « py » n’est pas reconnu | Installez l’outil concerné à l’étape 2, puis **fermez et rouvrez PowerShell**. Recommencez les deux commandes de version. |
| Python est présent mais 3.11 est introuvable | Tapez `py -0p` pour voir les versions installées. Installez Python **3.11** avec son lanceur, rouvrez PowerShell et vérifiez avec `py -3.11 --version`. |
| GitHub demande une connexion | Validez dans le navigateur avec le compte invité. Si seule une saisie de mot de passe apparaît dans le terminal, annulez et relancez l’installateur de Git for Windows en conservant **Git Credential Manager**. |
| « Repository not found » ou « Permission denied » | Ouvrez le dépôt dans votre navigateur avec le compte invité. Vérifiez l’adresse, l’acceptation de l’invitation et que la commande de clonage commence par **https://**. Si l’invitation a expiré, demandez-en une nouvelle au propriétaire. |
| Une bibliothèque refuse de s’installer | Vérifiez votre connexion et la version de Python. Dans le dossier du projet, relancez la deuxième commande de l’étape 4. Si Windows refuse l’écriture, utilisez un dossier personnel accessible. |
| Le navigateur n’affiche rien ou le port 5000 est déjà utilisé | Vérifiez l’adresse et les messages dans PowerShell. Si une autre fenêtre Job Bot fonctionne déjà, utilisez-la ou arrêtez-la avec **Ctrl+C** avant de relancer. Si un autre programme connu occupe le port, fermez-le normalement puis réessayez. |
| Le profil est invalide | Dans **Mon profil**, corrigez les champs signalés, notamment le métier et les compétences principales. Si le démarrage échoue, fermez Job Bot et restaurez un profil valide depuis votre ZIP privé. |
| L’offre ne s’enregistre pas | Vérifiez le titre, l’entreprise, les 80 caractères de description et le format du lien. Lisez le message près du formulaire. Si l’offre existe déjà, retrouvez-la dans **Toutes**. |
| Où sont mes données ? | Dans votre dossier Job Bot, **app\data** contient les offres et le suivi, **app\config** votre profil. Si tout paraît vide, vérifiez que vous avez démarré la bonne installation. Utilisez le ZIP pour transférer vos données. |

**Tests facultatifs.** Pour vérifier l’installation, depuis le dossier du projet, lancez `.\.venv\Scripts\python.exe -m unittest discover -s tests -v`. Ces tests utilisent des données fictives dans des dossiers temporaires. Le parcours graphique destiné au développement utilise les bibliothèques distinctes de `requirements-test.txt`.
