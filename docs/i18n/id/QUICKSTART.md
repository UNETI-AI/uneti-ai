<!-- translated-from: QUICKSTART.en.md sha256:785c8eed7bc0 -->
# UNETI AI - Mulai cepat

*[English](../../../QUICKSTART.en.md) · [Tiếng Việt](../../../QUICKSTART.md) · [简体中文](../zh/QUICKSTART.md) · [Español](../es/QUICKSTART.md) · [日本語](../ja/QUICKSTART.md) · [हिन्दी](../hi/QUICKSTART.md) · [Português](../pt-BR/QUICKSTART.md) · [한국어](../ko/QUICKSTART.md) · [Русский](../ru/QUICKSTART.md) · [Deutsch](../de/QUICKSTART.md) · [Français](../fr/QUICKSTART.md) · **Bahasa Indonesia** · [Türkçe](../tr/QUICKSTART.md)*

> Ini adalah terjemahan otomatis dari panduan mulai cepat berbahasa Inggris.

Jalankan UNETI AI dalam beberapa menit. Panduan lengkap: [docs/en/](../../../docs/en/README.md).

## Komputer pribadi (Windows, macOS) - unduh penginstal

Pasang UNETI AI seperti aplikasi biasa: unduh satu file, buka, lalu Anda punya ikon UNETI AI untuk diklik setiap hari. Penginstal memeriksa apa yang belum ada di komputer (Git, Python, Node, otak AI) dan hanya memasang itu.

- **Windows 10/11:** unduh [UNETI-AI-Setup.exe](https://github.com/uneti-ai/uneti-ai/releases/download/desktop/UNETI-AI-Setup.exe), klik dua kali, lalu tekan Next sampai selesai. Kemajuan pemasangan tampil di dalam jendela Setup itu sendiri, langkah demi langkah (beberapa menit), tanpa jendela hitam terpisah. Setelah selesai ada ikon UNETI AI di Desktop dan menu Start.
- **macOS 11 atau lebih baru:** unduh [UNETI-AI-macOS.zip](https://github.com/uneti-ai/uneti-ai/releases/download/desktop/UNETI-AI-macOS.zip), buka, seret **UNETI AI** ke **Applications**, lalu buka dari Launchpad. Aplikasi ini belum ditandatangani dengan Apple Developer ID, jadi macOS memblokir saat pertama dibuka: cara mengizinkannya ada di bagian unduhan yang diblokir di bawah. Saat pertama dibuka, UNETI AI menampilkan jendela yang memasang apa yang belum ada (beberapa menit; mungkin meminta Anda membuat akun admin UNETI AI dan kata sandi Mac sekali).

Mengklik ikon membuka UNETI AI di jendelanya sendiri (tanpa bilah alamat), UNETI AI berjalan bersama komputer, dan tombol **Update** di aplikasi berfungsi seperti biasa. Data Anda ada di folder `UNETI-AI` dalam folder pengguna; mencopot aplikasi tetap menyimpan folder itu.

**Melihat layar peringatan pada kali pertama itu normal.** Penginstal Windows sudah ditandatangani kode (penerbit: SignPath Foundation), tetapi file yang baru dirilis masih jarang diunduh, jadi browser atau Windows masih bisa menghentikannya pada kali pertama. Langkah di bawah meloloskannya dalam beberapa klik.

Apa yang diubah penginstal di komputer Anda, siapa yang menandatanganinya, dan apa yang dikirim UNETI AI ke mana: [Code signing policy](../../../docs/code-signing-policy.md) · [Privacy policy](../../../PRIVACY.md) (dalam bahasa Inggris).

Jika unduhan atau pembukaan pertama diblokir:
- Edge atau Chrome menampilkan "UNETI-AI-Setup.exe isn't commonly downloaded" dan tidak menyimpan file: di kotak Downloads, arahkan kursor ke baris itu, klik tiga titik, pilih **Keep**, lalu **Show more** dan **Keep anyway**.
- Windows menampilkan "Windows protected your PC": klik **More info**, pastikan penerbitnya tertulis **SignPath Foundation**, lalu klik **Run anyway**.
- Antivirus menghapus file: pulihkan dari karantina antivirus (atau izinkan di sana), lalu buka lagi.
- macOS bilang tidak bisa membuka aplikasi: buka **System Settings → Privacy & Security**, gulir ke bawah, klik **Open Anyway**, lalu buka UNETI AI lagi.

## Opsi 1 - VPS Hostinger (Docker Manager, sekali klik)

> 🛒 **Belum punya VPS?** [Sewa VPS Hostinger di sini](https://www.hostinger.com?REFERRALCODE=UNETIOS). Docker Manager sudah tersedia, jadi UNETI AI terpasang sekali klik. Setelah siap, kembali ke langkah di bawah.

1. hPanel → VPS → **Docker Manager** → **Compose** → **Compose from URL**.
2. Tempel URL ini:
   ```
   https://raw.githubusercontent.com/uneti-ai/uneti-ai/main/docker-compose.hostinger.yml
   ```
3. (Opsional, untuk HTTPS + domain) isi ini di kotak **Environment**:
   ```
   DOMAIN_NAME=uneti.<vps-hostname>.hstgr.cloud
   ```
   (Hostname ada di hPanel → VPS, contoh `uneti.srv1782015.hstgr.cloud`.)
4. **Deploy**. Tunggu 1-3 menit. Buka aplikasi dengan tombol **Open** (atau `https://<DOMAIN_NAME>`).
5. Saat pertama dijalankan, layar akan meminta Anda membuat akun admin. Setelah itu, login ke Claude Code sekali saja dari terminal container: `claude auth login --claudeai`.

Untuk memperbarui: tekan **Redeploy** di Docker Manager (image `:latest`, `pull_policy: always`). Data Brain tetap tersimpan di volume.

## Opsi 2 - Docker di mesin atau VPS apa pun

> 🛒 **Butuh VPS?** [VPS Hostinger](https://www.hostinger.com?REFERRALCODE=UNETIOS) juga bisa menjalankan opsi ini.

```
docker compose -f docker-compose.yml up -d
```
Buka http://localhost:7777. Untuk HTTPS lewat Caddy, tambahkan `-f docker-compose.https.yml`.

## Opsi 3 - Jalankan langsung (Windows, tanpa Docker)

1. Instal Python 3.12 + Node 22.
2. Di folder proyek, jalankan `setup.bat` sekali: script ini membuat .venv, menginstal dependency, dan menginstalkan dua engine CLI (Claude Code, Codex) untuk Anda.
3. `start-uneti.bat` untuk menjalankan di background (`stop-uneti.bat` untuk menghentikan).
4. Buka http://localhost:7777.

## Setelah berjalan

- **Pilih engine/model**: halaman **Models** (Claude Code, ChatGPT/Codex, Antigravity CLI, OpenRouter, OpenAI, Google Gemini, Anthropic API, Groq, Ollama).
- **Pasang koneksi** (POS, iklan, kalender, Zalo...) agar laporan memakai angka nyata: halaman **Apps**, lihat [docs/09](../../../docs/en/09-connections-and-business-data.md).
- **Backup Brain ke GitHub** agar data tidak hilang: halaman **Self-learning**, lihat [docs/18](../../../docs/en/18-github-backup.md).
- **Pantau pemakaian token**: halaman **Usage**, lihat [docs/23](../../../docs/en/23-usage-and-cost.md).

## Dokumentasi lengkap

Lihat [docs/en/README.md](../../../docs/en/README.md): satu panduan per fitur (chat/suara, knowledge graph, skill, agent, workflow, job berulang, Kanban, belajar mandiri, koneksi, Telegram, Zalo, plugin, keamanan, backup...). Panduan yang sama dalam bahasa Vietnam: [docs/README.md](../../../docs/README.md).

## Masalah umum

- **Tombol update di aplikasi tidak berfungsi di Hostinger**: memang dirancang begitu; di Hostinger gunakan **Redeploy** di Docker Manager. Tombol di aplikasi butuh Watchtower, dan Hostinger biasanya memblokir Docker socket.
- **ChatGPT/Codex bilang "model not supported"**: pilih model Codex yang valid di halaman Models (contoh `gpt-5.5`). Jangan pakai `gpt-5-mini` atau `gpt-4o`: itu model API dan akun Codex tidak bisa menjalankannya.
- Selengkapnya: [docs/17 - Pemecahan masalah](../../../docs/en/17-troubleshooting.md).
