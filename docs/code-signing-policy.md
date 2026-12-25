# Code signing policy

> **UNETI AI:** this copy is not signed. `UNETI-AI-Setup.exe` is published unsigned, and Windows warns before you open it ([how to install anyway](../QUICKSTART.en.md)). The rest of this page is the policy of the original project this copy is built from, kept for reference.

Free code signing provided by [SignPath.io](https://about.signpath.io/), certificate by [SignPath Foundation](https://signpath.org/).

> **Status (2026-12-06):** signing is on. `UNETI-AI-Setup.exe` is signed with the SignPath Foundation certificate, and Windows names **SignPath Foundation** as the publisher. A newly published file has little download history, so a browser or SmartScreen can still warn the first few times; [QUICKSTART](../QUICKSTART.en.md) shows the few clicks that get past it.

## What is signed

Only one file: **`UNETI-AI-Setup.exe`**, the Windows installer of UNETI AI, published on the [`desktop` release](https://github.com/uneti-ai/uneti-ai/releases/tag/desktop). The download link people use, https://github.com/uneti-ai/uneti-ai/releases/download/desktop/UNETI-AI-Setup.exe, serves a byte-for-byte copy of that signed file.

- It is built from this repository by the public workflow [`.github/workflows/desktop-installers.yml`](../.github/workflows/desktop-installers.yml), on GitHub-hosted runners, from [`packaging/windows/uneti-setup.iss`](../packaging/windows/uneti-setup.iss). Nobody builds or signs a release on a personal computer.
- It contains the installer script `bootstrap.ps1`, two short text pages, an icon and the wizard pictures. No third-party binary is packed inside it.
- The signing key never leaves SignPath. The workflow hands the freshly built file to SignPath, which checks that it came out of that workflow run, and returns it signed. The repository holds no certificate and no private key.
- The publisher shown by Windows is **SignPath Foundation**, which vouches that the file was built from this repository.

No other file of the project is signed: not the macOS disk image, not the scripts, not the Docker image.

## What the installer does

The installer is small because it downloads the rest. It tells you so on a page before it starts, and the two optional parts can be unticked:

1. Clones this repository from GitHub into `%USERPROFILE%\UNETI-AI` (a git clone, so the in-app **Update** button works).
2. Installs Git, Python and Node.js if they are missing, through winget or from git-scm.com, python.org and nodejs.org.
3. Installs the Python libraries listed in [`requirements.txt`](../requirements.txt).
4. Optional, ticked by default: installs four AI command-line tools **from their own vendors**: Claude Code (Anthropic), Codex (OpenAI), Antigravity CLI (Google) and Grok Build (xAI). They are separate products, not part of UNETI AI, with their own licenses and privacy policies. UNETI AI itself is MIT licensed and also runs without them, with an API key.
5. Optional, ticked by default: starts UNETI AI when you sign in to Windows.

Uninstalling (Windows Settings, Apps, **UNETI AI**) stops UNETI AI, removes the shortcuts and the start with Windows, and keeps the `UNETI-AI` folder with your notes until you delete it.

## Team roles

UNETI AI is maintained by one person, who holds every role. Multi-factor authentication is required on the GitHub account and on the SignPath account.

| Role | Who | What it means here |
| --- | --- | --- |
| Committers and reviewers | [Nguyen Minh Quy (@blogminhquy)](https://github.com/blogminhquy) | Owns the repository. Changes reach `main` only through a pull request with green CI. Pull requests from outside contributors are reviewed by the maintainer before they merge. |
| Approvers | [Nguyen Minh Quy (@blogminhquy)](https://github.com/blogminhquy) | Approves each signing request at SignPath by hand, after checking that it comes from a workflow run on `main`. |

## Privacy policy

This program will not transfer any information to other networked systems unless specifically requested by the user or the person installing or operating it, with one exception: a daily install count (a random ID, the version number and whether a paid add-on is active), on by default and turned off with one switch at the bottom of the Settings page.

The details, including the install count and the public files UNETI AI downloads on its own to check for updates, are in [PRIVACY.md](../PRIVACY.md).

## Checking a download

Right-click `UNETI-AI-Setup.exe`, **Properties**, **Digital Signatures**: a signed file lists **SignPath Foundation**. In PowerShell:

```
Get-AuthenticodeSignature .\UNETI-AI-Setup.exe | Format-List Status, SignerCertificate
```

`Status` must be `Valid`. A file that claims to be the UNETI AI installer and is signed by someone else, or a signed file that misbehaves, is a security problem: please report it as described in [SECURITY.md](../SECURITY.md).

## For the maintainer: switching signing on

The workflow already contains the signing job (`sign-windows`). It stays off until the repository has, under **Settings, Secrets and variables, Actions**:

| Kind | Name | Value |
| --- | --- | --- |
| Secret | `SIGNPATH_API_TOKEN` | API token of a SignPath user allowed to submit signing requests |
| Variable | `SIGNPATH_ORGANIZATION_ID` | Organization ID from the SignPath dashboard |
| Variable | `SIGNPATH_PROJECT_SLUG` | Slug of the project at SignPath |
| Variable | `SIGNPATH_SIGNING_POLICY_SLUG` | Slug of the signing policy (usually `release-signing`) |
| Variable | `SIGNPATH_ARTIFACT_CONFIGURATION_SLUG` | Optional. Empty uses the project's default artifact configuration |

The artifact the workflow submits is the zip GitHub makes of one file, so the artifact configuration at SignPath is a `zip-file` holding the installer:

```xml
<?xml version="1.0" encoding="utf-8"?>
<artifact-configuration xmlns="http://signpath.io/artifact-configuration/v1">
  <zip-file>
    <pe-file path="UNETI-AI-Setup.exe">
      <authenticode-sign/>
    </pe-file>
  </zip-file>
</artifact-configuration>
```

**Testing first.** With `SIGNPATH_SIGNING_POLICY_SLUG` set to `test-signing`, press **Run workflow** on *Desktop installers*. The job signs with SignPath's self-signed test certificate, checks that a signature is there, and keeps the file as the run artifact `UNETI-AI-Setup-testsigned` (Windows shows the signature as not trusted, which is expected). The release keeps the unsigned `.exe`: a test certificate never reaches users. Once SignPath imports the production certificate, change the variable to `release-signing`.

**Publishing a signed installer.** A merge to `main` does not run *Desktop installers* (since 2026-12-01 it runs on its own only for branches and pull requests). After a change to what the installer packs, press **Run workflow** on `main`. A run started by hand always replaces the `.exe`, so it always creates a signing request, and SignPath emails the approvers from `notifications@signpath.io`. The job waits up to two hours for the approval; a request nobody approves in time fails the job and publishes nothing, so press **Re-run failed jobs** and approve the new request. Once approved, the signed file replaces the one on the `desktop` release.

Then copy that same file to the download link, from a machine that holds the push token:

```
gh release download desktop --repo uneti-ai/uneti-ai --pattern UNETI-AI-Setup.exe
python tools/image/publish_download.py UNETI-AI-Setup.exe desktop/UNETI-AI-Setup.exe
```

Never publish a `.exe` built anywhere else (the cloud machine, a personal computer) at that link: it would be unsigned, and a new hash starts again from zero with SmartScreen.

Not signed yet: the uninstaller that Setup writes into the install folder. It never comes from a download, so SmartScreen does not judge it.
