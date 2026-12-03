"""Tiny translation helper.

Source strings are English; per-language translations live in the TABLES
below (Turkish first, the rest follow). No gettext, no .mo files; the string
tables are small enough to keep in code.

Contract (13-language task):
- Fresh profiles start in English; the OS locale never overrides that.
- The saved explicit choice persists across updates and restarts.
- Unknown codes fall back to English at runtime, but a fallback hit at
  release time means that language is NOT done.
"""

from i18n_tables import (
    DE1 as _DE1, DE2 as _DE2, DE3 as _DE3, DE4 as _DE4, DE5 as _DE5, DE6 as _DE6, DE7 as _DE7, ES1 as _ES1, ES2 as _ES2, ES3 as _ES3, ES4 as _ES4, ES5 as _ES5, ES6 as _ES6, ES7 as _ES7, FR1 as _FR1, FR2 as _FR2, FR3 as _FR3, FR4 as _FR4, FR5 as _FR5, FR6 as _FR6, FR7 as _FR7, IT1 as _IT1, IT2 as _IT2, IT3 as _IT3, IT4 as _IT4, IT5 as _IT5, IT6 as _IT6, IT7 as _IT7, PB1 as _PB1, PB2 as _PB2, PB3 as _PB3, PB4 as _PB4, PB5 as _PB5, PB6 as _PB6, PB7 as _PB7, RU1 as _RU1, RU2 as _RU2, RU3 as _RU3, RU4 as _RU4, RU5 as _RU5, RU6 as _RU6, RU7 as _RU7, PL1 as _PL1, PL2 as _PL2, PL3 as _PL3, PL4 as _PL4, PL5 as _PL5, PL6 as _PL6, PL7 as _PL7, NL1 as _NL1, NL2 as _NL2, NL3 as _NL3, NL4 as _NL4, NL5 as _NL5, NL6 as _NL6, NL7 as _NL7, ZH1 as _ZH1, ZH2 as _ZH2, ZH3 as _ZH3, ZH4 as _ZH4, ZH5 as _ZH5, ZH6 as _ZH6, ZH7 as _ZH7, JA1 as _JA1, JA2 as _JA2, JA3 as _JA3, JA4 as _JA4, JA5 as _JA5, JA6 as _JA6, JA7 as _JA7, KO1 as _KO1, KO2 as _KO2, KO3 as _KO3, KO4 as _KO4, KO5 as _KO5, KO6 as _KO6, KO7 as _KO7,
)

# Code + self-name label. English first and default; flags are never used
# as language identifiers.
LANGUAGES = [
    ("en", "English"),
    ("tr", "Türkçe"),
    ("de", "Deutsch"),
    ("es", "Español"),
    ("fr", "Français"),
    ("it", "Italiano"),
    ("pt-BR", "Português (Brasil)"),
    ("ru", "Русский"),
    ("pl", "Polski"),
    ("nl", "Nederlands"),
    ("zh-CN", "简体中文"),
    ("ja", "日本語"),
    ("ko", "한국어"),
]

CODES = {code for code, _ in LANGUAGES}

_lang = "en"


def resolve(code):
    """Known code -> itself; legacy 'auto'/unknown -> English default."""
    if code in CODES:
        return code
    return "en"


def set_language(code):
    global _lang
    _lang = resolve(code)


def language():
    return _lang


def t(text, **kwargs):
    table = TABLES.get(_lang)
    out = table.get(text, text) if table else text
    return out.format(**kwargs) if kwargs else out


# Turkish suffixes follow the vowels of the word they attach to, so "Claude'a"
# but "Codex'e". A name dropped into a sentence through t() cannot be inflected
# by the sentence, so it arrives already inflected. English takes the name as it
# is and puts the preposition in the sentence, where it belongs.
_TR_CASES = {
    "dative": {"Claude": "Claude'a", "Codex": "Codex'e", "Gemini": "Gemini'ye"},
    "accusative": {"Claude": "Claude'u", "Codex": "Codex'i", "Gemini": "Gemini'yi"},
}


def name(text, case=""):
    if _lang != "tr" or not case:
        return text
    return _TR_CASES.get(case, {}).get(text, text)


TR = {
    "cancelled": "İptal edildi",
    "Preparing installation. Approve the Windows permission request; this window stays open until setup is ready.": "Kurulum hazırlanıyor. Windows izin isteğini onaylayın; kurulum hazır olana kadar bu pencere açık kalır.",
    "not_checked": "Henüz kontrol edilmedi",
    "Could not save settings": "Ayarlar kaydedilemedi",
    "Close": "Kapat",
    "Show scan details": "Tarama ayrıntılarını göster",
    "This computer": "Bu bilgisayar",
    "Find engines and models…": "Motor ve model bul…",
    "Find local speech models": "Bilgisayardaki ses modellerini bul",
    "No model files yet": "Henüz model dosyası yok",
    "The engines are ready, but there is no model to run. Download a model, then choose it here.": "Motorlar hazır ama çalıştıracak model yok. Bir model indirin, sonra buradan seçin.",
    "Download model": "Model indir",
    "Your models, already on this computer": "Modelleriniz zaten bilgisayarınızda olabilir",
    "Preparing scan…": "Tarama hazırlanıyor…",
    "Scan progress": "Tarama ilerlemesi",
    "Discovered models": "Bulunan modeller",
    "Scan details and inaccessible locations appear here.": "Tarama ayrıntıları ve erişilemeyen konumlar burada görünür.",
    "Search another folder…": "Başka klasörde ara…",
    "Scan again": "Yeniden tara",
    "Stop scan": "Taramayı durdur",
    "Use this model": "Bu modeli kullan",
    "Searching for existing engines and models…": "Bilgisayardaki motor ve modeller aranıyor…",
    "Scan stopped. You can scan again or choose another folder.": "Tarama durduruldu. Yeniden tarayabilir veya başka klasör seçebilirsiniz.",
    "Searching… {count} models found · {files} entries checked": "Aranıyor… {count} model bulundu · {files} öğe kontrol edildi",
    "Checking CPU, CUDA and Vulkan… {done}/{total}": "CPU, CUDA ve Vulkan kontrol ediliyor… {done}/{total}",
    "{models} models found · {choices} choices available": "{models} model bulundu · {choices} kullanım seçeneği",
    "Unavailable": "Kullanılamıyor",
    "Native engines: {count}": "Doğrulanan yerel motor: {count}",
    "Validate on selection": "Seçildiğinde doğrulanacak",
    "Files found": "Dosyalar bulundu",
    "Backend unavailable": "Uygun motor kullanılamıyor",
    "Search limit reached. Some locations were not checked; select a specific folder to continue.": "Tarama sınırına ulaşıldı. Bazı konumlar kontrol edilemedi; devam etmek için belirli bir klasör seçebilirsiniz.",
    "No compatible models found. Search another folder or download a model in Settings.": "Uyumlu model bulunamadı. Başka bir klasörde arayın veya Ayarlar'dan model indirin.",
    "Choose a folder to search": "Aranacak klasörü seçin",
    "Stopping scan…": "Tarama durduruluyor…",
    "Validating the selected model and engine…": "Seçtiğiniz model ve motor doğrulanıyor…",
    "Could not use this model: {error}": "Bu model kullanılamadı: {error}",
    "Disconnect": "Bağlantıyı kaldır",
    "ready": "Hazır",
    "unavailable": "Kullanılamıyor",
    "unverified": "Bulundu; seçimde doğrulanacak",
    "denied": "Erişim engellendi",
    "timeout": "Zaman aşımı",
    "incompatible": "Uyumsuz",
    "missing": "Bulunamadı",
    "error": "Kontrol hatası",
    "CPU (whisper.cpp model)": "CPU (whisper.cpp modeli)",
    "Vulkan model needs downloading; the existing CPU model remains available in Automatic mode.": "Vulkan modeli indirilmeli; Otomatik modda mevcut CPU modeli kullanılmaya devam eder.",
    "AMD GPU (Vulkan)": "AMD ekran kartı (Vulkan)",
    "Vulkan could not start": "Vulkan başlatılamadı",
    "No usable AMD Vulkan device was found. Check the AMD driver.": "Kullanılabilir AMD Vulkan cihazı bulunamadı. AMD ekran kartı sürücüsünü kontrol edin.",
    "The Vulkan engine is missing. Scan, select or download it in Settings.": "Vulkan motoru bulunamadı. Ayarlar'dan tarayın, seçin veya indirin.",
    "The model is installed, but the Vulkan engine is missing. Download the engine to continue.": "Model kurulu, ancak Vulkan motoru eksik. Devam etmek için motoru indirin.",
    "Vulkan engine: {path}": "Vulkan motoru: {path}",
    "Vulkan engine ready. Hover here to see its location.": "Vulkan motoru hazır. Konumunu görmek için burada bekleyin.",
    "Vulkan engine": "Vulkan motoru",
    "Scan for engine": "Motoru tara",
    "Select engine…": "Motor seç…",
    "Select Vulkan engine": "Vulkan motorunu seçin",
    "Select a compatible whisper-cli.exe with Vulkan support.": "Vulkan destekli, uyumlu bir whisper-cli.exe seçin.",
    "Download engine": "Motoru indir",
    "Re-download": "Yeniden indir",
    "Download {name} again? The current model stays available until the replacement is verified.": "{name} modeli yeniden indirilsin mi? Yeni dosya doğrulanana kadar mevcut model kullanılabilir kalır.",
    "The Vulkan model {name} is not installed yet. Download it in Settings.": "Vulkan için {name} modeli henüz kurulu değil. Ayarlar'dan indirin.",
    "Vulkan reads 16 kHz, 16-bit WAV audio.": "Vulkan motoru 16 kHz, 16 bit WAV kaydı okur.",
    "Vulkan transcription failed: {error}": "Vulkan yazıya çevirme hatası: {error}",
    "Vulkan did not initialize a GPU backend.": "Vulkan motoru GPU üzerinde başlatılamadı.",
    "Vulkan failed; using CPU for this session: {error}": "Vulkan çalışmadı; bu oturumda CPU kullanılıyor: {error}",
    "Automatic uses NVIDIA CUDA, then AMD Vulkan, then CPU. AMD Vulkan needs a separate model download. An explicit GPU choice asks before switching to CPU after a failure.": "Otomatik seçim önce NVIDIA CUDA'yı, ardından AMD Vulkan'ı, ardından CPU'yu kullanır. AMD Vulkan için model ayrıca indirilir. GPU elle seçildiğinde hata sonrası CPU'ya geçmeden önce onay sorulur.",
    "CUDA could not start": "CUDA başlatılamadı",
    "Switch to CPU, save this setting and retry this recording?": "CPU'ya geçilsin, bu ayar kaydedilsin ve bu kayıt yeniden işlensin mi?",
    "CUDA libraries are missing or cannot load (packaging/dependency problem): {libraries}": "CUDA kitaplıkları eksik veya yüklenemiyor (paketleme/bağımlılık sorunu): {libraries}",
    "CTranslate2 CUDA initialization failed: {error}": "CTranslate2 CUDA başlatma hatası: {error}",
    "No usable NVIDIA GPU/driver was found (CUDA devices: {count}).": "Kullanılabilir NVIDIA GPU/sürücü bulunamadı (CUDA cihazı: {count}).",
    "CTranslate2/local engine could not load: {error}": "CTranslate2/yerel motor yüklenemedi: {error}",
    "CUDA initialization failed: {error}": "CUDA başlatılamadı: {error}",
    "CUDA transcription failed: {error}": "CUDA yazıya çevirme hatası: {error}",
    "Gemini did not finish the response ({reason}).": "Gemini yanıtı tamamlayamadı ({reason}).",
    "No speech content remains after cleanup.": "Temizleme sonrasında konuşma içeriği kalmadı.",
    "Controls": "Kontroller",
    "Details": "Ayrıntılar",
    "Audio and models": "Ses ve modeller",
    "Text and terms": "Metin ve terimler",
    "Use typed value": "Yazdığım değeri kullan",
    "Text": "Metin",
    "Yes": "Evet",
    "No": "Hayır",
    "OK": "Tamam",

    # --- tray ---------------------------------------------------------
    "Start recording": "Kaydı başlat",
    "Starting WordArc…": "WordArc açılıyor…",
    "Stop and transcribe": "Kaydı bitir ve yaz",
    "Working…": "İşleniyor…",
    "Cancel": "İptal",
    "Color": "Renk",
    "Undo": "Geri al",
    "Reset drawing": "Çizimi sıfırla",
    "Add text": "Metin ekle",
    "Text:": "Metin:",
    "Cancel recording": "Kaydı iptal et",
    "Cancel": "İptal",
    "Settings…": "Ayarlar…",
    "Restart": "Yeniden başlat",
    "Quit": "Çık",
    "WordArc: ready": "WordArc: hazır",
    "WordArc: recording": "WordArc: kaydediyor",
    "WordArc: working": "WordArc: işleniyor",

    # --- overlay / pipeline -------------------------------------------
    "Transcribing…": "Yazıya çevriliyor…",
    "Cleaning up…": "Temizleniyor…",
    "Pasting…": "Yapıştırılıyor…",
    "Pasted": "Yapıştırıldı",
    "Copied": "Panoya kopyalandı",
    "{action}: {preview}": "{action}: {preview}",
    "Cleanup skipped: {error}": "Temizleme atlandı: {error}",
    "Pasted raw, cleanup failed: {error}": "Ham metin yapıştırıldı, temizleme başarısız: {error}",
    "WordArc: cleanup failed": "WordArc: temizleme başarısız",
    "{service} rejected the API key (HTTP {code}). Open Settings and check it.":
        "{service} API anahtarını reddetti (HTTP {code}). Ayarlar'ı açıp kontrol et.",
    "{service} says the account is out of credit (HTTP 402).":
        "{service} hesapta kredi kalmadığını söylüyor (HTTP 402).",
    "{service} is rate limiting you (HTTP 429). Try again in a moment.":
        "{service} hız sınırı uyguluyor (HTTP 429). Birazdan tekrar dene.",
    "No speech detected": "Ses algılanmadı",
    "No speech detected ({level} dB)": "Ses algılanmadı ({level} dB)",
    "Discarded a stock phrase: “{text}”": "Kalıp cümle atıldı: “{text}”",
    "Discard stock phrases models invent for near-silent audio":
        "Sessize yakın seste modelin uydurduğu kalıp cümleleri at",
    "Whisper answers silence with things like “Thanks for watching”.":
        "Whisper sessizliğe “Altyazı M.K.” gibi şeylerle karşılık verir.",
    "Speech also has to rise {margin} dB above the recording's own noise "
    "floor, so this absolute floor rarely needs touching. Lower it if quiet "
    "speech gets dropped; raise it if noise still gets through.":
        "Konuşmanın ayrıca kaydın kendi gürültü tabanının {margin} dB üstüne "
        "çıkması gerekir; bu mutlak taban nadiren değiştirilir. Kısık konuşma "
        "eleniyorsa düşür, gürültü hâlâ geçiyorsa yükselt.",
    "Recording too short, speak for at least 0.3 s": "Ses çok kısa, en az 0,3 saniye konuş",
    "Live transcription failed.": "Canlı yazı başarısız oldu.",
    "Instant Transcription (Gemini)": "Anlık Çeviri (Gemini)",
    "Live transcript mode": "Canlı yazı modu",
    "Smart": "Akıllı",
    "Verbatim": "Birebir",
    "Smart removes filler words while you speak. Verbatim keeps "
    "every word, including fillers.": "Akıllı, konuşurken dolgu kelimelerini temizler. "
    "Birebir, dolgular dahil her kelimeyi aynen tutar.",
    "Live uses {model}; it cannot be changed. The model under "
    "Transcript cleanup tidies the text afterwards.":
        "Canlı, {model} kullanır; değiştirilemez. Ardından metni, "
        "\"Transkripti temizleme\" altındaki model düzenler.",
    "Sound wave style": "Ses dalgası biçimi",
    "Bars": "Çubuklar",
    "Spectrum": "Frekans",
    "Wave": "Dalga",
    "Capsules": "Kapsüller",
    "How the sound wave is drawn on the recording indicator. "
    "Spectrum and Capsules glow as you speak louder; Wave is a single "
    "flowing line.":
        "Ses dalgasının kayıt göstergesinde nasıl çizileceği. Frekans ve "
        "Kapsüller yüksek sesle konuştukça parlar; Dalga tek akıcı çizgidir.",
    "Live transcription stops at 8 minutes.": "Canlı yazı 8 dakikada durur.",
    "Connecting to live transcription…": "Canlı yazıya bağlanılıyor…",
    "Finishing live transcription…": "Canlı yazı tamamlanıyor…",
    "Unexpected error: {error}": "Beklenmeyen hata: {error}",

    # --- audio / paste errors -----------------------------------------
    "Could not open the microphone.": "Mikrofon açılamadı.",
    "Could not open the microphone: {error}": "Mikrofon açılamadı: {error}",
    "The sound device stopped responding.": "Ses aygıtı yanıt vermeyi durdurdu.",
    "Could not start recording: {error}": "Kayıt başlatılamadı: {error}",
    "Could not start the system loopback": "Sistem ses döngüsü başlatılamadı",
    "Could not open the clipboard.": "Pano açılamadı.",
    "Could not copy to clipboard: {error}": "Panoya kopyalanamadı: {error}",
    "Could not copy to the clipboard.": "Panoya kopyalanamadı.",
    "Could not send the paste keystroke.": "Yapıştırma tuşu gönderilemedi.",
    "Unknown key: {key}": "Bilinmeyen tuş: {key}",
    "Could not send the paste keystroke: {error}": "Yapıştırma tuşu gönderilemedi: {error}",
    "Paste failed: {error}": "Yapıştırma başarısız: {error}",

    # --- api errors ----------------------------------------------------
    "{service} API key is empty. Add it in Settings.":
        "{service} API anahtarı boş. Ayarlar'dan gir.",
    "Gemini API key is empty. Add it in Settings.":
        "Gemini API anahtarı boş. Ayarlar'dan gir.",
    "Transcript came back empty.": "Transkript boş döndü.",
    "The cleanup model returned an empty reply.": "Temizleme modeli boş yanıt döndü.",
    "Gemini returned no candidates.": "Gemini yanıt döndürmedi.",
    "Gemini returned an empty reply.": "Gemini boş yanıt döndürdü.",
    "Could not connect: {reason}": "Bağlantı kurulamadı: {reason}",
    "Could not parse the response: {error}": "Yanıt çözümlenemedi: {error}",
    "The selected Gemini model is unavailable. Open Settings and choose gemini-3.5-flash-lite or gemini-3.6-flash.":
        "Seçili Gemini modeli kullanılamıyor. Ayarlar'ı açıp gemini-3.5-flash-lite veya gemini-3.6-flash seçin.",
    "Gemini did not provide a file upload URL.": "Gemini dosya yükleme adresi vermedi.",
    "Gemini returned an invalid uploaded file.": "Gemini geçersiz bir yüklenen dosya yanıtı verdi.",
    "Gemini could not process the uploaded audio file.": "Gemini yüklenen ses dosyasını işleyemedi.",
    "Gemini did not finish processing the uploaded audio file.": "Gemini ses dosyasını zamanında işleyemedi.",

    # --- settings: tabs and general ------------------------------------
    "WordArc Settings": "WordArc Ayarları",
    "General": "Genel",
    "API and models": "API ve modeller",
    "Cleanup rules": "Temizleme kuralları",
    "Audio file": "Ses dosyası",
    "Shortcut": "Kısayol",
    "The key that starts and stops dictation.":
        "Dikteyi başlatıp durduran tuş.",
    "Where your voice comes in.": "Sesin nereden girdiği.",
    "Where the finished text goes.": "Bitmiş metnin nereye gittiği.",
    "How long a recording may run, and what is kept.":
        "Kaydın süresi ve nelerin saklandığı.",
    "An optional second pass that tidies the transcript.":
        "Transkripti toparlayan isteğe bağlı ikinci tur.",
    "Advanced": "Gelişmiş",
    "History": "Geçmiş",
    "Save": "Kaydet",
    "Theme": "Tema",
    "Tasks": "Görevler",
    "Records": "Kayıtlar",
    "Common": "Ortak",
    "Shared AI": "Ortak AI",
    "Settings": "Ayarlar",
    "Application": "Uygulama",
    "Search settings…": "Ayarlarda ara…",
    "No settings found": "Eşleşen ayar bulunamadı",
    "Record, transcribe and paste spoken text.":
        "Konuşmayı kaydedin, yazıya çevirin ve yapıştırın.",
    "Review and control locally stored transcripts.":
        "Yerelde saklanan dökümleri inceleyin ve yönetin.",
    "Gemini access and models shared by every task.":
        "Bütün görevlerin kullandığı Gemini erişimi ve modeller.",
    "Language, startup and appearance behavior.":
        "Dil, başlangıç ve görünüm davranışı.",
    "Open shared AI settings": "Ortak AI ayarlarını aç",
    "Transcription: {transcribe} · Cleanup: {cleanup}":
        "Transkripsiyon: {transcribe} · Temizleme: {cleanup}",
    "System instruction shared by dictation and optional agent or meeting cleanup.":
        "Dikte ile isteğe bağlı ajan ve toplantı temizlemesinin ortak sistem talimatı.",
    "Names and terms": "İsimler ve terimler",
    "Permissions are chosen separately for every command.":
        "İzinler her komut için ayrıca seçilir.",
    "Write access is chosen separately for every command.":
        "Yazma erişimi her komut için ayrıca seçilir.",
    "Audio file cleanup instruction": "Ses dosyası temizleme talimatı",
    "Store dictation and agent history on this computer":
        "Dikte ve ajan geçmişini bu bilgisayarda sakla",
    "Start": "Başlatma",
    "Sound": "Ses",
    "Output": "Çıktı",
    "Recording": "Kayıt",
    "Cleanup": "Temizleme",
    "Gemini": "Gemini",
    "Interface": "Arayüz",
    "Startup": "Başlangıç",
    "Support": "Destek",
    "Storage": "Saklama",
    "Options": "Seçenekler",
    "Agent instruction": "Ajan talimatı",
    "Minutes instruction": "Tutanak talimatı",
    "Cleanup instruction": "Temizleme talimatı",
    "Start WordArc when Windows starts":
        "Windows başladığında WordArc'ı başlat",
    "Starts WordArc for this Windows user without administrator permission.":
        "WordArc'ı yönetici izni istemeden bu Windows kullanıcısı için başlatır.",
    "Keep running in the system tray when the window is closed":
        "Pencere kapatıldığında sistem tepsisinde çalışmaya devam et",
    "When disabled, the title-bar close button, Escape and Alt+F4 quit WordArc.":
        "Kapalıyken başlık çubuğundaki X, Escape ve Alt+F4 WordArc'ı tamamen kapatır.",
    "API keys": "API anahtarları",
    "Add API": "API ekle",
    "Edit API": "API'yi düzenle",
    "Edit": "Düzenle",
    "Remove": "Kaldır",
    "Move up": "Yukarı taşı",
    "Move down": "Aşağı taşı",
    "Gemini API key": "Gemini API anahtarı",
    "API label (optional)": "API etiketi (isteğe bağlı)",
    "This API key is already listed.": "Bu API anahtarı zaten listede.",
    "last used: {when}": "son kullanım: {when}",
    "not used yet": "henüz kullanılmadı",
    "Today: {count}": "Bugün: {count}",
    "Total: {count}": "Toplam: {count}",
    "Used today": "Bugünkü kullanım",
    "All time": "Tüm zamanlar",
    "API {used} did not respond; trying API {number}...":
        "API {used} yanıt vermedi; API {number} deneniyor...",
    "All configured Gemini APIs failed.":
        "Yapılandırılmış tüm Gemini API'leri başarısız oldu.",
    "All configured Gemini APIs failed. Last error: {error}":
        "Yapılandırılmış tüm Gemini API'leri başarısız oldu. Son hata: {error}",
    "Store dictation history on this computer":
        "Dikte geçmişini bu bilgisayarda sakla",
    "  ·  legacy Agent record: {question}":
        "  ·  eski Ajan kaydı: {question}",
    "System instruction shared by dictation and optional meeting cleanup.":
        "Dikte ile isteğe bağlı toplantı temizlemesinin ortak sistem talimatı.",
    "Dark": "Koyu",
    "Light": "Açık",
    "Core behavior, audio input and appearance.":
        "Temel davranış, ses girişi ve görünüm.",
    "Gemini credentials and model choices.":
        "Gemini kimlik bilgileri ve model seçimleri.",
    "Control how spoken text is polished.":
        "Konuşma metninin nasıl düzenleneceğini belirleyin.",
    "Run spoken requests with explicit permissions.":
        "Sesli istekleri açık izinlerle çalıştırın.",
    "Capture microphone and system audio reliably.":
        "Mikrofon ve sistem sesini güvenilir biçimde kaydedin.",
    "Capture a screen region or the full display, then copy or save it.":
        "Ekranın bir bölgesini veya tamamını yakalayın; ardından kopyalayın ya da kaydedin.",
    "Select a screen region or capture the whole display.":
        "Ekranın bir bölgesini seçin veya tamamını yakalayın.",
    "Select a region or capture the active screen.":
        "Bir alan seçin veya etkin ekranı yakalayın.",
    "Capture a region on the active screen, then copy or save it.":
        "Etkin ekranda alan seçin, ardından kopyalayın veya kaydedin.",
    "Capture and save a screenshot from the active screen.":
        "Etkin ekrandan görüntü alın ve kaydedin.",
    "Capture this screen": "Bu ekranı yakala",
    "Capture active window": "Etkin pencereyi yakala",
    "Capture a region, write on it, then copy or save it.":
        "Bölge seç, üzerine yaz, sonra kopyala ya da kaydet.",
    "Pen": "Kalem",
    "Line": "Çizgi",
    "Arrow": "Ok",
    "Rectangle": "Dikdörtgen",
    "Ellipse": "Elips",
    "Highlight": "Vurgu",
    "Step": "Adım",
    "Blur": "Bulanık",
    "Pixelate": "Mozaik",
    "Width": "Kalınlık",
    "Fill": "Dolu",
    "Redo": "Yinele",
    "Edit text": "Metni düzenle",
    "Font": "Yazı tipi",
    "Size": "Boyut",
    "Bold": "Kalın yazı",
    "Italic": "Eğik",
    "Underline": "Altı çizili",
    "No active window is available for capture.": "Yakalanacak etkin pencere bulunamadı.",
    "Choose where new screenshots are saved by default.":
        "Yeni ekran görüntülerinin kaydedileceği varsayılan konumu seçin.",
    "Leave empty to use the Pictures/WordArc folder.":
        "Boş bırakırsanız Resimler/WordArc klasörü kullanılır.",
    "Screenshot": "Ekran görüntüsü",
    "Capture and save a screenshot.": "Ekran görüntüsü alın ve kaydedin.",
    "Screenshot failed: {error}": "Ekran görüntüsü alınamadı: {error}",
    "Screenshots": "Ekran görüntüleri",
    "PNG image (*.png)": "PNG görüntüsü (*.png)",
    "JPEG image (*.jpg *.jpeg)": "JPEG görüntüsü (*.jpg *.jpeg)",
    "JPEG XL image (*.jxl)": "JPEG XL görüntüsü (*.jxl)",
    "Screenshot options": "Ekran görüntüsü ayarları",
    "Capture": "Yakalama",
    "Capture screenshot": "Ekran görüntüsü al",
    "Capture shortcut": "Ekran görüntüsü kısayolu",
    "Press shortcut keys…": "Kısayol tuşlarına basın…",
    "Press the keys now…": "Şimdi tuşlara bas…",
    "Press Save to apply.": "Etkinleştirmek için Kaydet'e bas.",
    "Clear": "Temizle",
    "Windows reserves this combination: {shortcut}":
        "Windows bu kombinasyonu kullanıyor: {shortcut}",
    "This key combination cannot be assigned.":
        "Bu tuş kombinasyonu atanamıyor.",
    "Select area…": "Alan seç…",
    "Capture full screen": "Tüm ekranı yakala",
    "Select screenshot area": "Ekran görüntüsü alanını seçin",
    "Extract text (OCR)": "Metni ayıkla (OCR)",
    "Translate to Turkish": "Türkçeye çevir",
    "Text selection bar": "Metin seçim çubuğu",
    "Show a small toolbar next to selected text.":
        "Seçili metnin yanında küçük bir araç çubuğu gösterir.",
    "Off by default. Applies as soon as you save; no restart needed.":
        "Varsayılan olarak kapalı. Kaydedince hemen uygulanır; "
        "yeniden başlatma gerekmez.",
    "Explain": "Açıkla",
    "Summarize": "Özet",
    "The selection is too long.": "Seçim çok uzun.",
    "Screenshot translation": "Ekran görüntüsü çevirisi",
    "Translation copied to the clipboard.":
        "Çeviri panoya kopyalandı.",
    "Updates": "Güncellemeler",
    "Newer versions of WordArc.": "WordArc'ın yeni sürümleri.",
    "Check for updates": "Güncellemeleri denetle",
    "Download and install": "İndir ve kur",
    "Running version {version}.": "Kullanılan sürüm: {version}.",
    "Up to date — version {version}. Last check: {time}.": "Güncel — sürüm {version}. Son denetim: {time}.",
    "Checking…": "Denetleniyor…",
    "New version {version} is ready to download ({size} MB).": "Yeni sürüm {version} indirmeye hazır ({size} MB).",
    "You are on the newest version ({version}).": "En yeni sürümdesin ({version}).",
    "Downloading update… {done} / {total} MB": "Güncelleme iniyor… {done} / {total} MB",
    "Verifying the download…": "İndirilen dosya doğrulanıyor…",
    "Version {version} is ready. WordArc will restart to finish.": "{version} sürümü hazır. Bitirmek için WordArc yeniden başlayacak.",
    "Update available": "Güncelleme var",
    "Version {version} is out. Check it from Settings ▸ Updates.": "{version} sürümü çıktı. Ayarlar ▸ Güncellemeler bölümünden denetleyebilirsin.",
    "Updates are only available in the installed program.": "Güncelleme yalnız kurulu programda çalışır.",
    "Could not check for updates": "Güncelleme denetlenemedi",
    "Update": "Güncelleme",
    "Version {version} downloaded. WordArc is restarting.": "{version} indirildi. WordArc yeniden başlıyor.",
    "Update failed": "Güncelleme başarısız",
    "Update server could not be reached.": "Güncelleme sunucusuna ulaşılamadı.",
    "The update server returned an invalid response.": "Güncelleme sunucusu geçersiz yanıt verdi.",
    "Could not check for updates. Please try again.": "Güncellemeler denetlenemedi. Lütfen yeniden deneyin.",
    "Update check timed out. Please try again.": "Güncelleme denetimi zaman aşımına uğradı. Lütfen yeniden deneyin.",
    "The update download was interrupted.": "Güncelleme indirmesi yarıda kesildi.",
    "The download ended before the file was complete.": "İndirme dosya tamamlanmadan bitti.",
    "The checksum of the downloaded file does not match.": "İndirilen dosyanın sağlama toplamı uyuşmuyor.",
    "The newest release has no {asset} asset.": "Yayınlanan en yeni sürümde {asset} dosyası yok.",
    "Version number not understood: {version}": "Sürüm numarası anlaşılamadı: {version}",
    "No readable text found in the capture.":
        "Alınan görüntüde okunabilir metin bulunamadı.",
    "Text extracted — copied to the clipboard.":
        "Metin ayıklandı — panoya kopyalandı.",
    "Could not read text from the capture.":
        "Alınan görüntüden metin okunamadı.",
    "Drag to select · Esc to cancel": "Alanı seçmek için sürükleyin · İptal için Esc",
    "Drag handles to adjust · double-click to confirm":
        "Kenar tutamaçlarıyla ayarlayın · onaylamak için çift tıklayın",
    "Copy image": "Görüntüyü kopyala",
    "Save image…": "Görüntüyü kaydet…",
    "Save screenshot": "Ekran görüntüsünü kaydet",
    "PNG image (*.png);;JPEG image (*.jpg *.jpeg)":
        "PNG görüntüsü (*.png);;JPEG görüntüsü (*.jpg *.jpeg)",
    "Could not write the image file.": "Görüntü dosyası yazılamadı.",
    "No screen is available for capture.": "Yakalanabilecek ekran bulunamadı.",
    "Windows could not capture the screen.": "Windows ekran görüntüsünü alamadı.",
    "Screen has an invalid size.": "Ekran boyutu geçersiz.",
    "Select an area at least 2 × 2 pixels.": "En az 2 × 2 piksellik bir alan seçin.",

    "Choose folder…": "Klasör seç…",
    "Choose screenshot folder": "Ekran görüntüsü klasörünü seçin",
    "Save folder": "Kayıt klasörü",
    "Image format": "Görüntü biçimi",
    "Review and retry meeting summaries.":
        "Toplantı özetlerini inceleyin ve yeniden deneyin.",
    "Transcribe an existing recording.":
        "Var olan bir kaydı yazıya çevirin.",
    "Choose global keyboard shortcuts.":
        "Genel klavye kısayollarını seçin.",
    "Control local plaintext transcript retention.":
        "Yerel açık metin döküm saklamayı yönetin.",
    "Settings saved": "Ayarlar kaydedildi",
    "Interface language": "Arayüz dili",
    "Automatic (system)": "Otomatik (sistem)",
    "Turkish": "Türkçe",
    "English": "İngilizce",
    "Applies as soon as you save: the window is rebuilt in that language.":
        "Kaydettiğin anda geçerli olur: pencere o dilde yeniden kurulur.",
    "Microphone": "Mikrofon",
    "Default microphone": "Varsayılan mikrofon",
    "Built-in": "Dahili",
    "Speech language": "Konuşma dili",
    "Detect automatically": "Otomatik algıla",
    "German": "Almanca",
    "French": "Fransızca",
    "Spanish": "İspanyolca",
    "Arabic": "Arapça",
    "Paste the text into the focused window": "Metni odaktaki pencereye yapıştır",
    "Paste key": "Yapıştırma tuşu",
    "Terminals usually want Ctrl+Shift+V. Change this if pasting does nothing.":
        "Terminaller genelde Ctrl+Shift+V ister. Yapıştırma çalışmıyorsa bunu değiştir.",
    "Restore the previous clipboard after pasting":
        "Yapıştırdıktan sonra eski pano içeriğini geri koy",
    "Indicator corner": "Gösterge köşesi",
    "bottom-left": "sol-alt",
    "bottom-right": "sağ-alt",
    "top-left": "sol-üst",
    "top-right": "sağ-üst",
    "Longest recording": "En uzun kayıt",
    " s": " sn",
    "Skip silent recordings (don't call the API)":
        "Sessiz kayıtları atla (API'ye gönderme)",
    "Silence threshold": "Sessizlik eşiği",
    "Keep audio files (%LOCALAPPDATA%\\WordArc\\recordings)":
        "Ses kaydını sakla (%LOCALAPPDATA%\\WordArc\\recordings)",

    # --- settings: api --------------------------------------------------
    "Keys": "Anahtarlar",
    "Speech to text": "Sesi yazıya çevirme",
    "Transcript cleanup": "Transkripti temizleme",
    "Clean all transcripts with a model": "Tüm yazıları modelle temizle",
    "Master switch for dictation, meeting and audio file cleanup. Each tab can still be changed on its own afterwards.": "Dikte, toplantı ve ses dosyası temizliği için ana düğme. Her sekme sonradan tek başına değiştirilebilir.",
    "API key": "API anahtarı",
    "Model": "Model",
    "AIza… (falls back to GEMINI_API_KEY)": "AIza… (boşsa GEMINI_API_KEY kullanılır)",
    "Google Gemini": "Google Gemini",
    "Test": "Test et",
    "Trying…": "Deneniyor…",
    "Connection works. {count} models visible.":
        "Bağlantı tamam. {count} model görünüyor.",
    "Clean the transcript with a model": "Transkripti bir modelle temizle",
    "Thinking": "Düşünme",
    "Model's own default": "Modelin kendi varsayılanı",
    "Off": "Kapalı",
    "Minimal": "En az",
    "Low": "Düşük",
    "Medium": "Orta",
    "High": "Yüksek",
    "Very high": "Çok yüksek",
    "Maximum": "En yüksek",
    "How long a thinking model may reason before it answers. Cleanup is a light "
    "job, so more thinking mostly costs time and tokens. Models that cannot "
    "think ignore this.":
        "Düşünebilen bir modelin yanıtlamadan önce ne kadar düşüneceği. Temizleme "
        "hafif bir iş, fazla düşünmenin çoğunlukla getirisi süre ve token. "
        "Düşünemeyen modeller bunu yok sayar.",
    "Fetch model list": "Model listesini çek",
    "Fetching model list…": "Model listesi çekiliyor…",
    "Could not fetch the list: {error}": "Liste alınamadı: {error}",
    "{count} models loaded.": "{count} model yüklendi.",
    "Key works, no spending limit set.": "Anahtar çalışıyor, harcama sınırı yok.",
    "Key works. Used {usage} of {limit}.":
        "Anahtar çalışıyor. {limit} sınırının {usage} kadarı kullanılmış.",

    # --- settings: prompt ------------------------------------------------
    "System instruction given to the cleanup model. This is where you decide "
    "how much it may touch your words.":
        "Temizleme modeline verilen sistem talimatı. Ne kadar müdahale edeceğini "
        "burada belirlersin.",
    "Dictation": "Dikte",
    "Used instead when an audio or video file is cleaned up. It is written for "
    "subtitles: lines stay where they are, nothing is shortened, and misheard "
    "words are repaired from the context.":
        "Bir ses ya da video dosyası temizlenirken bunun yerine bu kullanılır. "
        "Altyazı için yazılmıştır: satırlar yerinde kalır, hiçbir şey kısaltılmaz, "
        "yanlış duyulan kelimeler bağlamdan düzeltilir.",
    "Reset to default": "Varsayılana döndür",
    "Names and terms you say often (optional). They go to the transcription "
    "model as a hint, and to the cleanup model as a glossary, so it can repair "
    "the ones that still come out wrong.":
        "Sık kullandığın isimler ve terimler (isteğe bağlı). Transkripsiyon "
        "modeline ipucu, temizleme modeline sözlük olarak gider; böylece yanlış "
        "çıkanları düzeltebilir.",

    # --- settings: audio file --------------------------------------------
    "Transcribe an existing audio or video file with the same models.":
        "Var olan bir ses ya da video dosyasını aynı modellerle yazıya çevir.",
    "Choose file…": "Dosya seç…",
    "No file selected": "Dosya seçilmedi",
    "Select an audio file": "Bir ses dosyası seç",
    "Audio and video files": "Ses ve video dosyaları",
    "All files": "Tüm dosyalar",
    "Add timestamps": "Zaman damgası ekle",
    "Prefixes every chunk with [mm:ss], so the transcript can be "
    "saved as subtitles (.srt).":
        "Her parçanın başına [dd:ss] koyar, transkript altyazı (.srt) "
        "olarak kaydedilebilir.",
    "The selected file no longer exists.": "Seçili dosya artık yok.",
    "No speech was heard on {sides}. The recording is kept.":
        "{sides} tarafında hiç konuşma duyulmadı. Kayıt saklanıyor.",
    "The audio held no recognisable speech. The recording is kept.":
        "Seste tanınabilir konuşma yoktu. Kayıt saklanıyor.",
    "Unnamed audio device": "Adsız ses aygıtı",
    "Language": "Dil",
    "Error": "Hata",
    "Run the cleanup model afterwards": "Sonrasında temizleme modelinden geçir",
    "With its own rules, under Cleanup rules: written for subtitles, so the "
    "lines keep their place and nothing is shortened.":
        "Kendi kurallarıyla, Temizleme kuralları sekmesinin altında: altyazı için "
        "yazılmıştır, satırlar yerinde kalır ve hiçbir şey kısaltılmaz.",
    "Transcribe": "Yazıya çevir",
    "Stop": "Durdur",
    "Stop reading": "Okumayı durdur",
    "Copy": "Kopyala",
    "Save as .txt": "'.txt' olarak kaydet",
    "Save as .srt": "'.srt' olarak kaydet",
    "Subtitles, timed from the segments. Needs the timestamps option.":
        "Altyazı; zamanlaması bölüm damgalarından gelir. Zaman damgası seçeneği "
        "işaretliyken çalışır.",
    "No timestamped lines to turn into subtitles.":
        "Altyazıya çevrilecek zaman damgalı satır yok.",
    "Save transcript": "Transkripti kaydet",
    "Pick an audio or video file to transcribe.":
        "Yazıya çevrilecek ses veya video dosyasını seç.",
    "How the transcript should look.": "Transkriptin nasıl görüneceği.",
    "The finished text.": "Bitmiş metin.",
    "Your Gemini API keys, used one after another.":
        "Gemini API anahtarları sırayla kullanılır.",
    "The local model {name} is not installed yet. Download it in Settings.":
        "{name} modeli henüz kurulu değil. Ayarlar'dan indir.",
    "The local speech engine is missing. Reinstall WordArc to get it back.":
        "Yerel ses motoru eksik. Geri gelmesi için WordArc'ı yeniden kur.",
    "The download helper is missing. Reinstall WordArc to get it back.":
        "İndirme yardımcısı eksik. Geri gelmesi için WordArc'ı yeniden kur.",
    "Could not load the local model: {error}":
        "Yerel model yüklenemedi: {error}",
    "Unknown local model: {name}": "Bilinmeyen yerel model: {name}",
    "Local transcription failed: {error}":
        "Yerel yazıya çevirme başarısız: {error}",
    "The recording was empty.": "Kayıt boştu.",
    "The local model reads {rate} kHz audio, but this recording is {actual} kHz.":
        "Yerel model {rate} kHz ses okur, ama bu kayıt {actual} kHz.",
    "The local model reads 16-bit audio.": "Yerel model 16 bit ses okur.",
    "The model that turns speech into text.":
        "Konuşmayı yazıya çeviren model.",
    "Local model": "Yerel model",
    "Cloud model": "Bulut modeli",
    "Batch Transcription (Gemini)": "Toplu Çeviri (Gemini)",
    "Local (this computer)": "Yerel (bu bilgisayar)",
    "Download": "İndir",
    "quick, 141 MB": "hızlı, 141 MB",
    "middle, 464 MB": "orta, 464 MB",
    "hardest audio, 1,5 GB": "en zor ses, 1,5 GB",
    "Local transcribes on this computer and sends no audio anywhere. "
    "Batch Transcription and Instant Transcription use Gemini and need "
    "an API key: Batch Transcription types up a recording after it "
    "ends, Instant Transcription streams your speech as you speak "
    "and shows the words while you are still talking.":
        "Yerel, sesi bu bilgisayarda yazıya çevirir ve hiçbir yere göndermez. "
        "Toplu Çeviri ve Anlık Çeviri, Gemini kullanır ve API anahtarı ister: "
        "Toplu Çeviri, kayıt bittikten sonra yazıya çevirir; Anlık Çeviri ise "
        "konuşurken akıtır ve kelimeleri sen daha konuşurken gösterir.",
    "Measured on Turkish dictation. base is quick and the smallest download; "
    "small is in between; large-v3-turbo reads hardest audio most reliably and "
    "never invents a closing sentence.":
        "Türkçe dikte üzerinde ölçüldü. base hızlı ve indirmesi en küçük; small "
        "arasında; large-v3-turbo en zor sesi en güvenilir okur ve kapanış "
        "cümlesi uydurmaz.",
    "{name} is installed ({size}) and ready.":
        "{name} kurulu ({size}) ve hazır.",
    "{name} is not downloaded yet — {size}. Downloaded once, it works "
    "offline after that.":
        "{name} henüz indirilmedi — {size}. Bir kez indirildikten sonra "
        "internetsiz de çalışır.",
    "Downloading {name}…": "{name} indiriliyor…",
    "Automatic": "Otomatik",
    "Device": "Cihaz",
    "Install": "Kur",
    "Installing…": "Kuruluyor…",
    "Automatic uses the Nvidia GPU when its driver and CUDA runtime "
    "answer, otherwise the CPU. Forcing Nvidia GPU fails with a clear "
    "message when CUDA is missing instead of silently using the CPU.":
        "Otomatik, sürücüsü ve CUDA çalışması yanıt veren Nvidia GPU'yu "
        "kullanır, yoksa CPU'ya geçer. Nvidia GPU'ya zorlamak, CUDA yokken "
        "sessizce CPU'ya geçmek yerine açık bir hata verir.",
    "The local engine needs {packages}. Install them "
    "automatically and continue with the setup?":
        "Yerel motor için {packages} gerekli. Otomatik kurulup kuruluma "
        "devam edilsin mi?",
    "GPU support is not downloaded yet. Install it from Settings, Speech "
    "to text, or switch the device to Automatic.":
        "GPU desteği henüz indirilmedi. Ayarlar, Ses ve modellerden kurun "
        "ya da cihazı Otomatik'e alın.",
    "GPU support ({size}) is not installed yet. Download it "
    "first, then the {name} model? Answering No downloads "
    "only the model for CPU use.":
        "GPU desteği ({size}) henüz kurulu değil. Önce o, sonra {name} "
        "modeli indirilsin mi? Hayır derseniz yalnız model iner, CPU ile "
        "kullanılır.",
    "{name} is installed ({size}) and ready. GPU support "
    "({cuda_size}) can be downloaded; until then the model "
    "runs on CPU.":
        "{name} kurulu ({size}) ve hazır. GPU desteği ({cuda_size}) "
        "indirilebilir; o zamana kadar model CPU ile çalışır.",
    "GPU support ready.": "GPU desteği hazır.",
    "GPU support": "GPU desteği",
    "GPU support has no verified build yet.":
        "GPU desteğinin doğrulanmış yapısı henüz yok.",
    "The GPU support file is damaged. Try again.":
        "GPU desteği dosyası bozuk. Yeniden deneyin.",
    "The GPU support file is incomplete. Try again.":
        "GPU desteği dosyası eksik. Yeniden deneyin.",
    "Nvidia GPU was requested, but no usable CUDA device was "
    "found. Check the driver and the CUDA runtime, or switch the "
    "device back to Automatic.":
        "Nvidia GPU istendi, ama kullanılabilir CUDA cihazı bulunamadı. "
        "Sürücüyü ve CUDA çalışmasını denetle ya da cihazı Otomatik'e al.",
    "Could not install the local speech engine: {error}":
        "Yerel ses motoru kurulamadı: {error}",
    "Could not download {name}: {error}": "{name} indirilemedi: {error}",
    "Delete the downloaded {name} model? {size} goes back to the disk. "
    "Nothing else is touched.":
        "İndirilen {name} modeli silinsin mi? {size} diskte yerine geri "
        "gelir. Başka hiçbir şeye dokunulmaz.",
    "The model that tidies transcripts.": "Transkripti toparlayan model.",
    "Words the models should spell right.":
        "Modellerin doğru yazması gereken kelimeler.",
    "Language and appearance.": "Dil ve görünüm.",
    "What happens when Windows and WordArc start.":
        "Windows ve WordArc açıldığında ne olacağı.",
    "When something breaks.": "Bir şey bozulduğunda.",
    "Text files": "Metin dosyaları",
    "Subtitle files": "Altyazı dosyaları",
    "Converting audio…": "Ses dönüştürülüyor…",
    "Splitting into {count} chunks…": "{count} parçaya bölünüyor…",
    "Transcribing chunk {index}/{count}…": "{index}/{count} parça yazıya çevriliyor…",
    "Done: {chars} characters.": "Bitti: {chars} karakter.",
    "Stopped.": "Durduruldu.",
    "Waiting for permission…": "İzin bekleniyor…",
    "Agent permission": "Ajan izni",
    "How may the agent handle this command?": "Ajan bu komutu nasıl ele alabilir?",
    "Read only": "Salt okunur",
    "Allow changes once": "Değişikliklere bir kez izin ver",
    "Choose a valid working directory in Settings before allowing changes.":
        "Değişiklik izni vermeden önce Ayarlar'dan geçerli bir çalışma klasörü seçin.",
    "Failed: {error}": "Başarısız: {error}",
    "ffmpeg not found. Install it to transcribe files.":
        "ffmpeg bulunamadı. Dosya çevirmek için kur.",
    "Could not read the file: {error}": "Dosya okunamadı: {error}",
    "Saved: {path}": "Kaydedildi: {path}",

    # --- settings: shortcut ------------------------------------------------
    "Install as a Windows shortcut": "Windows kısayolu olarak kur",
    "Remove": "Kaldır",
    "Active shortcut: {shortcut}": "Etkin kısayol: {shortcut}",
    "No shortcut set.": "Kısayol yok.",
    "Works the moment you save — no logout needed. The key does not reach the "
    "focused application.":
        "Kaydeder kaydetmez çalışır — oturumu yenilemek gerekmez. Tuş odaktaki "
        "uygulamaya iletilmez.",
    "The shortcut is registered with Windows and takes effect immediately.":
        "Kısayol Windows'a kaydedilir ve anında etkili olur.",
    "Shortcut conflict": "Kısayol çakışması",
    "{shortcut} is assigned to both {first} and {second}.":
        "{shortcut}, hem {first} hem de {second} için atanmış. Farklı tuşlar seçin.",
    "{shortcut} is also used by:\n\n{list}\n\nInstall anyway?":
        "{shortcut} şu girdilerde de kullanılıyor:\n\n{list}\n\nYine de kurulsun mu?",
    "Shortcut saved: {shortcut}\nKWin only reads this file at startup, so it "
    "will not fire until you log out and back in. To use it right away, turn on "
    "the built-in listener.":
        "Kısayol kaydedildi: {shortcut}\nKWin bu dosyayı yalnızca açılışta okuduğu için "
        "oturumu yeniden açana kadar tetiklenmez. Hemen kullanmak istersen "
        "yerleşik dinleyiciyi aç.",
    "Could not parse the shortcut: {shortcut}": "Kısayol çözümlenemedi: {shortcut}",
    "Could not register the shortcut. Another program may already be using it: {shortcut}":
        "Kısayol kaydedilemedi. Başka bir program kullanıyor olabilir: {shortcut}",

    # --- settings: history --------------------------------------------------
    "Copy selected to clipboard": "Seçiliyi panoya kopyala",
    "Delete selected": "Seçiliyi sil",
    "Clear history": "Geçmişi temizle",
    "Store dictation history on this computer": "Dikte geçmişini bu bilgisayarda sakla",
    "Open diagnostics folder": "Tanılama klasörünü aç",
    "Meeting minutes and transcripts are stored as readable text files under %LOCALAPPDATA%\\WordArc\\meetings.":
        "Toplantı tutanakları ve dökümleri %LOCALAPPDATA%\\WordArc\\meetings altında okunabilir metin dosyaları olarak saklanır.",
    "Reload": "Yenile",
    "{ts}  ({duration} s)": "{ts}  ({duration} sn)",
    "Keep at most": "En fazla",
    " entries": " kayıt",
    "no limit": "sınırsız",
    "Once the history passes this many entries, the oldest one is dropped "
    "every time a new one arrives. Set it to 0 to keep everything.":
        "Geçmiş bu sayıyı aştıktan sonra, her yeni kayıt geldiğinde en eski kayıt "
        "silinir. Hepsini tutmak için 0 yaz.",
    "Delete the {count} selected entries?": "Seçili {count} kayıt silinsin mi?",
    "Delete the whole history? This cannot be undone.":
        "Geçmişin tamamı silinsin mi? Bu geri alınamaz.",

    # --- asking Claude Code -------------------------------------------------
    "Ask {name}": "{name} sor",
    "Stop and ask {name}": "Kaydı bitir ve {name} sor",
    "Start a new conversation": "Yeni konuşma başlat",
    "Start a new conversation now": "Şimdi yeni konuşma başlat",
    "Stop {name}": "{name} durdur",
    "Stopping…": "Durduruluyor…",
    "Stopped.": "Durduruldu.",
    "{name} starts fresh next time.": "{name} bir sonrakine sıfırdan başlayacak.",
    "WordArc: talking to {name}": "WordArc: {name} ile konuşuyor",
    "WordArc: recording for {name}": "WordArc: {name} için kaydediyor",
    "Asking {name}…": "{name} soruluyor…",
    "{name}: {preview}": "{name}: {preview}",
    "{name} answered, but: {error}": "{name} cevapladı, ama: {error}",
    "WordArc: {name} could not do all of it": "WordArc: {name} her şeyi yapamadı",
    "Running a command…": "Komut çalıştırıyor…",
    "Reading…": "Okuyor…",
    "Looking through files…": "Dosyalara bakıyor…",
    "Searching the files…": "Dosyalarda arıyor…",
    "Editing a file…": "Dosya düzenliyor…",
    "Writing a file…": "Dosya yazıyor…",
    "Searching the web…": "İnternette arıyor…",
    "Reading a web page…": "Web sayfası okuyor…",
    "Handing it to a subagent…": "Alt ajana devrediyor…",
    "Planning…": "Planlıyor…",
    "Using {name}…": "{name} kullanıyor…",
    "Thinking…": "Düşünüyor…",
    "{binary} not found. Install it, or pick another provider under "
    "Settings → Agent.":
        "{binary} bulunamadı. Kur ya da Ayarlar → Ajan sekmesinden başka bir "
        "sağlayıcı seç.",
    "Could not run {binary}: {error}": "{binary} çalıştırılamadı: {error}",
    "{service} exited with code {code}.": "{service} {code} koduyla çıktı.",
    "It did not finish within {seconds} seconds.":
        "{seconds} saniye içinde bitmedi.",
    "Claude ended with an error.": "Claude bir hatayla sonlandı.",
    "Codex ended with an error.": "Codex bir hatayla sonlandı.",
    "{service} answered with nothing.": "{service} boş cevap verdi.",
    "It was not allowed to use: {tools}": "Şunları kullanmasına izin yoktu: {tools}",
    "The model returned an empty reply.": "Model boş cevap döndürdü.",

    # --- settings: the agent ------------------------------------------------
    "Agent": "Ajan",
    "How it runs": "Nasıl çalışıyor",
    "Runs on": "Şunun üstünde çalışır",
    "Where it runs": "Nerede çalışsın",
    "More thinking is slower, and you are standing in front of the screen while "
    "it happens. Worth it for a job that has to be worked out rather than "
    "looked up.":
        "Daha çok düşünmek daha yavaştır ve bu sırada ekranın başında bekliyor "
        "olursun. Bakılıp bulunacak değil, çözülmesi gereken işler için değer.",
    "Claude Code": "Claude Code",
    "Codex": "Codex",
    "Codex's own default": "Codex'in kendi varsayılanı",
    "Sandbox": "Kum havuzu",
    "Read anything, write in the working directory":
        "Her şeyi okusun, çalışma dizinine yazsın",
    "Read only": "Yalnızca okusun",
    "No sandbox at all": "Kum havuzu hiç olmasın",
    "Needs no program installed, only an API key.":
        "Kurulu bir programa değil, yalnızca bir API anahtarına ihtiyaç duyar.",
    "{binary} is not on your PATH, so this cannot run yet. Install it, or pick "
    "another one above.":
        "{binary} PATH'te değil, dolayısıyla bu henüz çalışamaz. Kur ya da "
        "yukarıdan başka birini seç.",
    "The conversation": "Konuşma",
    "The answer": "Cevap",
    "Found: {path}": "Bulundu: {path}",
    "No shortcut set. The tray menu asks it too.":
        "Kısayol yok. Tepsi menüsünden de sorulabilir.",
    "A name like “sonnet” always means the newest model of that line. Opus "
    "thinks harder and answers slower, which is felt here more than anywhere "
    "else: you are standing in front of the screen.":
        "“sonnet” gibi bir ad her zaman o serinin en yenisini seçer. Opus daha "
        "çok düşünür ve daha geç cevaplar; bu da en çok burada hissedilir, "
        "çünkü ekranın başında bekliyorsun.",
    "Permissions": "İzinler",
    "Decide on its own, with the safety checks on":
        "Kendi karar versin, güvenlik denetimleri açık",
    "Allow everything": "Her şeye izin ver",
    "Only what needs no permission": "Yalnızca izin gerektirmeyenler",
    "Working directory": "Çalışma dizini",
    "Choose…": "Seç…",
    "Give up after": "Şu süreden sonra vazgeç",
    "A command still running after this is given up on. The tray menu can stop "
    "one earlier.":
        "Bu süreden sonra hâlâ süren komuttan vazgeçilir. Tepsi menüsünden daha "
        "erken de durdurulabilir.",
    "Carry on for": "Şu kadar süre sürsün",
    "every command on its own": "her komut ayrı",
    "Commands within this long of each other are one conversation, so “and move "
    "that to Thursday” knows what “that” is. After it, the next command starts "
    "fresh.":
        "Birbirinden bu kadar süre içinde gelen komutlar tek bir konuşmadır; "
        "böylece “onu perşembeye al” dediğinde “o”nun ne olduğu bilinir. Bu "
        "sürenin ardından bir sonraki komut sıfırdan başlar.",
    "No conversation going.": "Süren bir konuşma yok.",
    "Last used {minutes} min ago.": "En son {minutes} dk önce kullanıldı.",
    "Paste it into the focused window": "Odaktaki pencereye yapıştır",
    "It is copied to the clipboard either way.": "Panoya her hâlükârda kopyalanır.",
    "Clean the transcript up before sending it": "Göndermeden önce transkripti temizle",
    "Off by default: Claude reads through “erm” and “you know” without help, "
    "and cleanup costs an API call and a second or two.":
        "Varsayılan olarak kapalı: Claude “eee” ve “hani”yi yardımsız da okur, "
        "temizlik ise bir API çağrısına ve bir iki saniyeye mal olur.",
    "Told to the agent alongside every command, on top of whatever your own "
    "configuration already says.":
        "Her komutla birlikte ajana söylenir, kendi yapılandırmanın zaten "
        "söylediklerinin üstüne eklenir.",
    "  ·  asked Claude: {question}": "  ·  Claude'a soruldu: {question}",

    # --- meetings: tray and pipeline ---------------------------------------
    "Record a meeting": "Toplantı kaydet",
    "End the meeting and write it up": "Toplantıyı bitir ve tutanağı çıkar",
    "Writing the meeting up…": "Tutanak çıkarılıyor…",
    "Discard the meeting": "Toplantıyı iptal et",
    "Ending the meeting…": "Toplantı bitiriliyor…",
    "WordArc: in a meeting": "WordArc: toplantıda",
    "WordArc: in a meeting ({time})": "WordArc: toplantıda ({time})",
    "WordArc: writing the meeting up": "WordArc: tutanak çıkarıyor",
    "Meeting recorded, writing it up…": "Toplantı kaydedildi, tutanak çıkarılıyor…",
    "Meeting written up: {title}": "Tutanak hazır: {title}",
    "WordArc: the meeting is written up": "WordArc: tutanak hazır",
    "Meeting failed: {error}": "Toplantı başarısız: {error}",
    "WordArc: the meeting could not be written up": "WordArc: tutanak çıkarılamadı",
    "Transcription": "Yazıya dökme",
    "Open recording": "Kaydı aç",
    "Play the selected meeting's WAV file with the default app.":
        "Seçili toplantının WAV dosyasını varsayılan uygulamayla aç.",
    "Could not list the recording ({error}). Audio kept: {path}":
        "Kayıt listelenemedi ({error}). Ses kaydı duruyor: {path}",
    "The recording cannot be read: {path} ({error})":
        "Ses kaydı okunamıyor: {path} ({error})",
    "The recording cannot be read: {path} (no audio)":
        "Ses kaydı okunamıyor: {path} (ses yok)",
    "The recording is cut off and is not listed as complete: {path}":
        "Ses kaydı yarıda kesilmiş, tam kayıt olarak listelenmiyor: {path}",
    "Dictation is set to Instant transcription; this recording "
    "is transcribed with Batch transcription. To replay meetings "
    "live instead, choose Instant in the meeting's Transcription "
    "setting.":
        "Dikte Anlık çeviride; bu kayıt Toplu çeviriyle yazıya dökülüyor. "
        "Toplantıları canlı oynatmak için toplantının Yazıya dökme ayarında "
        "Anlık'ı seç.",
    "Live transcription needs {want} Hz audio, the recording has {have} Hz.":
        "Canlı çeviri {want} Hz ses ister, kayıtta {have} Hz var.",
    "Live slice {index}/{count} failed: {error}":
        "Canlı parça {index}/{count} başarısız: {error}",
    "Every stopped recording is kept, so a meeting can be retried "
    "with another engine from the Meeting tab. Only Cancel or Delete "
    "removes it.":
        "Durdurulan her kayıt saklanır; toplantı, Toplantı sekmesinden başka "
        "bir motorla yeniden denenebilir. Kaydı yalnız İptal veya Sil kaldırır.",
    "Which engine turns the recording into text. This is not the "
    "minutes model above it. Same as dictation follows the dictation "
    "choice; a dictation Live choice falls back to Batch and says so. "
    "Local never uploads the audio: a local failure is reported, "
    "the cloud is not used instead.":
        "Kaydı hangi motorun yazıya dökeceği. Üstteki tutanak modelinden "
        "farklıdır. Diktedekiyle aynı, dikte seçimini izler; dikte Anlık "
        "ise Topluya döner ve bunu söyler. Yerel, sesi asla yüklemez: "
        "yerel hata verirse bildirilir, yerine bulut kullanılmaz.",
    "{error}\n\nThe recording has been kept. Settings → Meeting can try again.":
        "{error}\n\nSes kaydı duruyor. Ayarlar → Toplantı üzerinden yeniden "
        "denenebilir.",
    "{error}\n\nThe recording has been kept at {path}. Settings → "
    "Meeting can try again.":
        "{error}\n\nSes kaydı şurada duruyor: {path}. Ayarlar → Toplantı "
        "üzerinden yeniden denenebilir.",
    "Recording saved. The previous meeting is still being written up, so start "
    "this one from Settings → Meeting when it is done.":
        "Kayıt saklandı. Önceki toplantının tutanağı hâlâ çıkarılıyor; bu kaydı o "
        "bitince Ayarlar → Toplantı üzerinden başlat.",
    "The recording stopped on its own; the sound device may have gone away. "
    "Keeping what was captured.":
        "Kayıt kendiliğinden durdu, ses aygıtı çekilmiş olabilir. O ana kadar "
        "kaydedilen saklanıyor.",
    "ffmpeg not found. Install it to record a meeting.":
        "ffmpeg bulunamadı. Toplantı kaydı için kur.",
    "Could not work out which speaker output to record. Pick one in "
    "Settings → Meeting.":
        "Hangi ses çıkışının kaydedileceği anlaşılamadı. Ayarlar → Toplantı "
        "sekmesinden seç.",
    "Nothing was recorded: {error}": "Hiçbir şey kaydedilmedi: {error}",
    "Transcribing {side}: {index}/{count}…":
        "{side} yazıya çevriliyor: {index}/{count}…",
    "you": "sen",
    "the others": "karşı taraf",
    "Cleaning up {index}/{count}…": "Temizleniyor {index}/{count}…",
    "Writing the minutes…": "Tutanak yazılıyor…",
    "Neither side of the recording had any speech in it.":
        "Kaydın iki tarafında da konuşma yok.",
    "This recording is not a two-channel meeting.":
        "Bu kayıt iki kanallı bir toplantı kaydı değil.",
    "The recording is gone: {path}": "Ses kaydı yerinde yok: {path}",
    "Meeting": "Toplantı",
    "Transcript": "Transkript",
    "{minutes} min": "{minutes} dk",
    "{hours} h {minutes} min": "{hours} sa {minutes} dk",

    # --- settings: meeting --------------------------------------------------
    "Minutes": "Tutanaklar",
    "Your microphone plus whatever comes out of your speakers.":
        "Mikrofonun ve hoparlörden çıkan ses birlikte.",
    "Labels for the two sides of the conversation.":
        "Konuşmanın iki tarafının etiketleri.",
    "The model that turns the transcript into minutes.":
        "Transkripti tutanağa çeviren model.",
    "How long a meeting may run, and what is kept.":
        "Toplantı süresi ve nelerin saklandığı.",
    "A meeting is recorded from two devices at once: your microphone and "
    "whatever comes out of your speakers. Nothing has to guess who was "
    "speaking, because the two never share a channel.":
        "Toplantı iki aygıttan aynı anda kaydedilir: mikrofonun ve hoparlöründen "
        "çıkan ses. Kimin konuştuğunun tahmin edilmesi gerekmez, çünkü ikisi hiç "
        "aynı kanala girmez.",
    "Sound": "Ses",
    "Same as dictation": "Diktedekiyle aynı",
    "Current output": "Geçerli çıkış",
    "Meeting audio source": "Toplantı ses kaynağı",
    "The other participants": "Karşı tarafın sesi",
    "Wear headphones if you can. Through speakers your microphone hears the "
    "other side as well, and although a line that lands on both channels at "
    "once is dropped again, the repair is never as clean as not needing it.":
        "Yapabiliyorsan kulaklık tak. Hoparlörde mikrofonun karşı tarafı da "
        "duyar; aynı anda iki kanala birden düşen satır ayıklanıyor ama bu "
        "onarım, hiç gerekmemesi kadar temiz olmuyor.",
    "Who is talking": "Kimler konuşuyor",
    "Me": "Ben",
    "Other side": "Karşı taraf",
    "You": "Sen",
    "The other end": "Karşı taraf",
    "Expected": "Beklenen kişiler",
    "One name per line": "Her satıra bir isim",
    "Everyone on the far end shares one label: they reach you as a single mixed "
    "signal. The names go to the transcription model so they come out spelled "
    "right, and to the minutes, which may use one for a line only when the "
    "conversation itself makes clear who was speaking.":
        "Karşı taraftaki herkes tek bir etiketi paylaşır; sana tek bir karışım "
        "olarak gelirler. İsimler, doğru yazılsınlar diye transkripsiyon modeline "
        "ve tutanağa gider; tutanak bir satıra ancak konuşmanın kendisi kimin "
        "konuştuğunu açık ediyorsa isim yazar.",
    "Unlike cleanup, this one is worth some thinking: it has to hold a whole "
    "meeting in its head and work out what was actually decided.":
        "Temizlemenin aksine burada düşünmenin karşılığı var: model bütün "
        "toplantıyı aklında tutup neyin gerçekten karara bağlandığını çıkarmak "
        "zorunda.",
    "Clean the transcript up first": "Önce transkripti temizle",
    "Runs the cleanup model over the transcript before the minutes are written, "
    "keeping the timestamps and the speaker labels.":
        "Tutanak yazılmadan önce transkripti temizleme modelinden geçirir; zaman "
        "damgaları ve konuşmacı etiketleri korunur.",
    "Recording": "Kayıt",
    " min": " dk",
    "Longest meeting": "En uzun toplantı",
    "Keep the recording after the minutes are written":
        "Tutanak çıktıktan sonra ses kaydını sakla",
    "A run that fails keeps its recording either way, so it can be tried again "
    "from the Meeting tab. This is about the ones that worked.":
        "Başarısız olan bir işlemin kaydı zaten saklanır, Toplantı sekmesinden "
        "yeniden denenebilsin diye. Buradaki ayar başarıyla bitenler için.",
    "none": "yok",
    "Type a key combination first.": "Önce bir tuş kombinasyonu yaz.",
    "No shortcut set. The tray menu starts a meeting too.":
        "Kısayol yok. Toplantıyı tepsi menüsünden de başlatabilirsin.",
    "System instruction given to the minutes model.":
        "Tutanak modeline verilen sistem talimatı.",
    "Pick a meeting to read it.": "Okumak için bir toplantı seç.",
    "Write it up": "Tutanağı çıkar",
    "Open the folder": "Klasörü aç",
    "waiting to be written up": "tutanak bekliyor",
    "transcript ready, minutes missing": "transkript hazır, tutanak eksik",
    "failed": "başarısız",
    "Nothing has been written yet.": "Henüz bir şey yazılmadı.",
    "Done: {title}": "Bitti: {title}",
    "This one is being written up right now.": "Bunun tutanağı şu anda çıkarılıyor.",
    "Delete this meeting, its minutes and its recording?":
        "Bu toplantı, tutanağı ve ses kaydı silinsin mi?",

    # --- ui design + language cleanup ----------------------------------
    "File": "Dosya",
    "Models, language, startup and appearance.":
        "Modeller, dil, başlangıç ve görünüm.",
    "Stored only in Windows Credential Manager.":
        "Yalnız Windows Kimlik Bilgisi Yöneticisi'nde saklanır.",
}

TR.update({
    "Latest dictation": "Son dikte", "Your next dictation appears here.": "Bir sonraki dikten burada görünecek.",
    "Ready": "Hazır", "Recording…": "Kaydediliyor…",
    "Artificial intelligence": "Yapay zekâ", "API keys": "API anahtarları", "Application": "Uygulama",
    "Search…": "Ara…", "Select": "Seç", "No matches": "Eşleşme bulunamadı",
})

TR["Copied raw, cleanup failed: {error}"] = "Ham metin kopyalandı, temizleme başarısız: {error}"

TR.update({
    "No dictation history yet.": "Henüz dikte geçmişi yok.",
    "No meetings yet.": "Henüz toplantı yok.",
    "Add an API key to use cloud models.": "Bulut modellerini kullanmak için API anahtarı ekle.",
})

TR.update({
    "Not enough disk space for the local model.": "Yerel model için yeterli disk alanı yok.",
    "Audio stays on this computer. Cleanup sends the text to Gemini when enabled.": "Ses bu bilgisayarda kalır. Temizleme açıkken metin Gemini’ye gönderilir.",
    "Audio stays on this computer. Cleanup is off; the raw transcript is used.": "Ses bu bilgisayarda kalır. Temizleme kapalı; ham metin kullanılır.",
    "Connecting…": "Bağlanıyor…", "Calculating…": "Hesaplanıyor…", "{seconds} s": "{seconds} sn",
    "{done} / {total} · {speed}/s · Remaining: {eta}": "{done} / {total} · {speed}/sn · Kalan: {eta}",
    "Verifying files…": "Dosyalar doğrulanıyor…", "Retrying connection…": "Bağlantı yeniden deneniyor…",
    "Download stopped. Press Download to resume.": "İndirme durduruldu. Devam etmek için İndir'e bas.",
    "Model ready: {name}": "Model hazır: {name}",
})

TR.update({
    "Academic English": "Akademik İngilizce",
    "Checking local speech device…": "Yerel ses aygıtı kontrol ediliyor…",
    "Could not check the local speech device.": "Yerel ses aygıtı kontrol edilemedi.",
    "Game English": "Oyun İngilizcesi",
    "Translating…": "Çevriliyor…",
    "Translate dictation to English": "Dikteyi İngilizceye çevir",
})

TR.update({
    # Reading aloud (Speak tab, EMA Lightning Turkish TTS).
    "Speak": "Seslendir",
    "Read Turkish text aloud with a small local voice.": "Türkçe metni küçük bir yerel sesle okut.",
    "Read aloud": "Sesli oku",
    "Save audio…": "Sesi kaydet…",
    "Format": "Biçim",
    "Speed": "Hız",
    "Reading aloud": "Sesli okuma",
    "Default format": "Varsayılan biçim",
    "Default speed": "Varsayılan hız",
    "Play automatically when ready": "Hazır olunca kendiliğinden çal",
    "Read-selection shortcut": "Seçimi okuma kısayolu",
    "Stop shortcut": "Durdurma kısayolu",
    "Model status": "Model durumu",
    "Reading part {done} of {total}…": "Bölüm okunuyor {done}/{total}…",
    "Reading stopped.": "Okuma durduruldu.",
    "There is no readable text.": "Okunacak metin yok.",
    "Downloading the Turkish voice model (~34 MB)…": "Türkçe ses modeli indiriliyor (~34 MB)…",
    "Voice model download failed.": "Ses modeli indirilemedi.",
    "Voice engine needs onnxruntime: {error}": "Ses motoru için onnxruntime gerekli: {error}",
    "Model download needs huggingface_hub: {error}": "Model indirmek için huggingface_hub gerekli: {error}",
    "Audio export failed: {error}": "Ses dışa aktarılamadı: {error}",
    "Reading finished: {name}": "Okuma bitti: {name}",
    "Voice model ready.": "Ses modeli hazır.",
    "Already reading…": "Zaten bir okuma sürüyor…",
    "Could not read the selection.": "Seçim okunamadı.",
    "Reading the selection…": "Seçim okunuyor…",
    "Recent readings": "Son okumalar",
    "No readings yet.": "Henüz okuma yok.",
    "Text to read": "Okunacak metin",
    "Reading…": "Okunuyor…",
    "Save audio": "Sesi kaydet",
    "Audio files": "Ses dosyaları",
    "Downloads on first read (~34 MB).": "İlk okumada indirilir (~34 MB).",
    "Turkish text-to-speech on the Speak tab.": "Sekmedeki Türkçe metin seslendirme.",
    "The Turkish text to read aloud.": "Sesli okunacak Türkçe metin.",
    "Audio files saved from this tab.": "Bu sekmeden kaydedilen ses dosyaları.",
    "PDF reading needs pymupdf.": "PDF okumak için pymupdf gerekli.",
    "Unsupported file type: {suffix}": "Desteklenmeyen dosya türü: {suffix}",
    "Reading file {done} of {total}: {name}": "Dosya okunuyor {done}/{total}: {name}",
    "Files": "Dosyalar",
    "Recent": "Son okumalar",
    "Text and PDF files to turn into audio, in order.": "Sese çevrilecek metin ve PDF dosyaları, sırayla.",
    "Add files…": "Dosya ekle…",
    "Convert all to audio": "Tümünü sese çevir",
    "Clear list": "Listeyi temizle",
    "Text and PDF files": "Metin ve PDF dosyaları",
    "Convert to audio and read": "Sese çevir ve oku",
    "Reading the capture…": "Görüntü okunuyor…",
    "Audio output timed out.": "Ses çıkışı zaman aşımına uğradı.",
})

# Break reminder: English is the source; TR lives above. Germanic/Romance
# tables are translated; ru/pl/zh-CN/ja/ko keep the English source until the
# rollout translates them (the UI falls back to English by design).
_BR_DE = {
    "Break reminder": "Pausenerinnerung",
    "Stand up every 30 minutes: 25 min work + 5 min break.": "Alle 30 Minuten aufstehen: 25 Min. Arbeit + 5 Min. Pause.",
    "Take regular breaks from the screen.": "Regelmäßig Pausen vom Bildschirm einlegen.",
    "Remind me to stand up": "Erinnere mich ans Aufstehen",
    "Off by default; turn it on here or from the tray menu.": "Standardmäßig ausgeschaltet; hier oder über das Tray-Menü einschalten.",
    "Work minutes": "Arbeitszeit (Min.)",
    "Break minutes": "Pausenzeit (Min.)",
    "Snooze minutes": "Aufschub (Min.)",
    "How long to work before the reminder.": "Wie lange vor der Erinnerung gearbeitet wird.",
    "How long the break lasts once you start it.": "Wie lange die Pause nach dem Start dauert.",
    "How long snoozing postpones the reminder.": "Wie lange das Aufschieben die Erinnerung verzögert.",
    "Corner": "Ecke",
    "Timing": "Zeiten",
    "How long each part lasts, in minutes.": "Dauer der einzelnen Abschnitte in Minuten.",
    "Position": "Position",
    "Where the small timer sits.": "Wo der kleine Timer angezeigt wird.",
    "Where the small timer sits. Drag it anywhere; the position is kept.": "Wo der kleine Timer angezeigt wird. Frei positionierbar; die Position wird gespeichert.",
    "Time for a break": "Zeit für eine Pause",
    "Stand up and walk a little.": "Steh auf und geh ein wenig umher.",
    "Start the break": "Pause starten",
    "Snooze {minutes} min": "{minutes} Min. aufschieben",
    "Snooze 1 min": "1 Min. aufschieben",
    "Snooze 5 min": "5 Min. aufschieben",
    "Snooze 10 min": "10 Min. aufschieben",
    "Could not read the saved API keys, so nothing was saved. Reopen Settings and try again.": "Gespeicherte API-Schlüssel konnten nicht gelesen werden, daher wurde nichts gespeichert. Einstellungen erneut öffnen und erneut versuchen.",
    "Pause": "Anhalten",
    "Pause break timer": "Pausentimer anhalten",
    "Resume": "Fortsetzen",
    "until the break": "bis zur Pause",
    "break — walk a little": "Pause – geh ein wenig umher",
    "paused": "angehalten",
    "Lower background audio while dictating": "Hintergrundaudio während des Diktierens leiser stellen",
    "Lowers the speaker/headphone volume while recording, then restores it. Playback keeps playing.": "Senkt die Lautsprecher-/Kopfhörerlautstärke während der Aufnahme und stellt sie danach wieder her. Die Wiedergabe läuft weiter.",
    "Reduction": "Absenkung",
    "Translate": "Übersetzen",
    "Dictation settings": "Diktiereinstellungen",
    "Meeting settings": "Besprechungseinstellungen",
    "Audio file settings": "Audiodatei-Einstellungen",
    "Speak settings": "Vorlese-Einstellungen",
    "Screenshot settings": "Screenshot-Einstellungen",
    "Audio file cleanup": "Audiobereinigung",
    "Transcription": "Transcription",
    "Open recording": "Open recording",
    "Play the selected meeting's WAV file with the default app.": "Play the selected meeting's WAV file with the default app.",
    "Could not list the recording ({error}). Audio kept: {path}": "Could not list the recording ({error}). Audio kept: {path}",
    "The recording cannot be read: {path} ({error})": "The recording cannot be read: {path} ({error})",
    "The recording cannot be read: {path} (no audio)": "The recording cannot be read: {path} (no audio)", "The recording is cut off and is not listed as complete: {path}": "The recording is cut off and is not listed as complete: {path}",
    "Dictation is set to Instant transcription; this recording is transcribed with Batch transcription. To replay meetings live instead, choose Instant in the meeting's Transcription setting.": "Dictation is set to Instant transcription; this recording is transcribed with Batch transcription. To replay meetings live instead, choose Instant in the meeting's Transcription setting.",
    "Live transcription needs {want} Hz audio, the recording has {have} Hz.": "Live transcription needs {want} Hz audio, the recording has {have} Hz.",
    "Live slice {index}/{count} failed: {error}": "Live slice {index}/{count} failed: {error}",
    "Every stopped recording is kept, so a meeting can be retried with another engine from the Meeting tab. Only Cancel or Delete removes it.": "Every stopped recording is kept, so a meeting can be retried with another engine from the Meeting tab. Only Cancel or Delete removes it.",
    "Which engine turns the recording into text. This is not the minutes model above it. Same as dictation follows the dictation choice; a dictation Live choice falls back to Batch and says so. Local never uploads the audio: a local failure is reported, the cloud is not used instead.": "Which engine turns the recording into text. This is not the minutes model above it. Same as dictation follows the dictation choice; a dictation Live choice falls back to Batch and says so. Local never uploads the audio: a local failure is reported, the cloud is not used instead.",
    "{error}\n\nThe recording has been kept at {path}. Settings → Meeting can try again.": "{error}\n\nThe recording has been kept at {path}. Settings → Meeting can try again.",
}

_BR_ES = {
    "Break reminder": "Recordatorio de pausas",
    "Stand up every 30 minutes: 25 min work + 5 min break.": "Levántate cada 30 minutos: 25 min de trabajo + 5 min de pausa.",
    "Take regular breaks from the screen.": "Haz pausas regulares frente a la pantalla.",
    "Remind me to stand up": "Recuérdame levantarme",
    "Off by default; turn it on here or from the tray menu.": "Desactivado por defecto; actívalo aquí o desde el menú de la bandeja.",
    "Work minutes": "Minutos de trabajo",
    "Break minutes": "Minutos de pausa",
    "Snooze minutes": "Minutos de aplazamiento",
    "How long to work before the reminder.": "Cuánto trabajar antes del recordatorio.",
    "How long the break lasts once you start it.": "Cuánto dura la pausa una vez iniciada.",
    "How long snoozing postpones the reminder.": "Cuánto aplaza el recordatorio.",
    "Corner": "Esquina",
    "Timing": "Duración",
    "How long each part lasts, in minutes.": "Cuánto dura cada parte, en minutos.",
    "Position": "Posición",
    "Where the small timer sits.": "Dónde se muestra el temporizador.",
    "Where the small timer sits. Drag it anywhere; the position is kept.": "Dónde se muestra el temporizador. Arrástralo donde quieras; la posición se guarda.",
    "Time for a break": "Hora de una pausa",
    "Stand up and walk a little.": "Levántate y camina un poco.",
    "Start the break": "Empezar la pausa",
    "Snooze {minutes} min": "Aplazar {minutes} min",
    "Snooze 1 min": "Aplazar 1 min",
    "Snooze 5 min": "Aplazar 5 min",
    "Snooze 10 min": "Aplazar 10 min",
    "Could not read the saved API keys, so nothing was saved. Reopen Settings and try again.": "No se pudieron leer las claves de API guardadas, por lo que no se guardó nada. Vuelva a abrir Ajustes e inténtelo de nuevo.",
    "Pause": "Pausar",
    "Pause break timer": "Pausar temporizador",
    "Resume": "Continuar",
    "until the break": "para la pausa",
    "break — walk a little": "pausa — camina un poco",
    "paused": "en pausa",
    "Lower background audio while dictating": "Bajar el audio de fondo al dictar",
    "Lowers the speaker/headphone volume while recording, then restores it. Playback keeps playing.": "Baja el volumen del altavoz/auriculares durante la grabación y luego lo restaura. La reproducción continúa.",
    "Reduction": "Reducción",
    "Translate": "Traducir",
    "Dictation settings": "Ajustes de dictado",
    "Meeting settings": "Ajustes de reunión",
    "Audio file settings": "Ajustes de archivo de audio",
    "Speak settings": "Ajustes de lectura",
    "Screenshot settings": "Ajustes de captura",
    "Audio file cleanup": "Limpieza de audio",
    "Transcription": "Transcription",
    "Open recording": "Open recording",
    "Play the selected meeting's WAV file with the default app.": "Play the selected meeting's WAV file with the default app.",
    "Could not list the recording ({error}). Audio kept: {path}": "Could not list the recording ({error}). Audio kept: {path}",
    "The recording cannot be read: {path} ({error})": "The recording cannot be read: {path} ({error})",
    "The recording cannot be read: {path} (no audio)": "The recording cannot be read: {path} (no audio)", "The recording is cut off and is not listed as complete: {path}": "The recording is cut off and is not listed as complete: {path}",
    "Dictation is set to Instant transcription; this recording is transcribed with Batch transcription. To replay meetings live instead, choose Instant in the meeting's Transcription setting.": "Dictation is set to Instant transcription; this recording is transcribed with Batch transcription. To replay meetings live instead, choose Instant in the meeting's Transcription setting.",
    "Live transcription needs {want} Hz audio, the recording has {have} Hz.": "Live transcription needs {want} Hz audio, the recording has {have} Hz.",
    "Live slice {index}/{count} failed: {error}": "Live slice {index}/{count} failed: {error}",
    "Every stopped recording is kept, so a meeting can be retried with another engine from the Meeting tab. Only Cancel or Delete removes it.": "Every stopped recording is kept, so a meeting can be retried with another engine from the Meeting tab. Only Cancel or Delete removes it.",
    "Which engine turns the recording into text. This is not the minutes model above it. Same as dictation follows the dictation choice; a dictation Live choice falls back to Batch and says so. Local never uploads the audio: a local failure is reported, the cloud is not used instead.": "Which engine turns the recording into text. This is not the minutes model above it. Same as dictation follows the dictation choice; a dictation Live choice falls back to Batch and says so. Local never uploads the audio: a local failure is reported, the cloud is not used instead.",
    "{error}\n\nThe recording has been kept at {path}. Settings → Meeting can try again.": "{error}\n\nThe recording has been kept at {path}. Settings → Meeting can try again.",
}

_BR_FR = {
    "Break reminder": "Rappel de pause",
    "Stand up every 30 minutes: 25 min work + 5 min break.": "Levez-vous toutes les 30 minutes : 25 min de travail + 5 min de pause.",
    "Take regular breaks from the screen.": "Faites des pauses régulières loin de l'écran.",
    "Remind me to stand up": "Rappelez-moi de me lever",
    "Off by default; turn it on here or from the tray menu.": "Désactivé par défaut ; activez-le ici ou depuis le menu de la barre d'état.",
    "Work minutes": "Minutes de travail",
    "Break minutes": "Minutes de pause",
    "Snooze minutes": "Minutes de report",
    "How long to work before the reminder.": "Durée de travail avant le rappel.",
    "How long the break lasts once you start it.": "Durée de la pause une fois commencée.",
    "How long snoozing postpones the reminder.": "De combien le report retarde le rappel.",
    "Corner": "Coin",
    "Timing": "Durées",
    "How long each part lasts, in minutes.": "Durée de chaque partie, en minutes.",
    "Position": "Position",
    "Where the small timer sits.": "Où s'affiche le minuteur.",
    "Where the small timer sits. Drag it anywhere; the position is kept.": "Où s'affiche le minuteur. Déplacez-le librement ; la position est conservée.",
    "Time for a break": "L'heure de la pause",
    "Stand up and walk a little.": "Levez-vous et marchez un peu.",
    "Start the break": "Commencer la pause",
    "Snooze {minutes} min": "Reporter de {minutes} min",
    "Snooze 1 min": "Reporter de 1 min",
    "Snooze 5 min": "Reporter de 5 min",
    "Snooze 10 min": "Reporter de 10 min",
    "Could not read the saved API keys, so nothing was saved. Reopen Settings and try again.": "Impossible de lire les clés API enregistrées, rien n'a été enregistré. Rouvrez les Paramètres et réessayez.",
    "Pause": "Suspendre",
    "Pause break timer": "Suspendre le minuteur",
    "Resume": "Reprendre",
    "until the break": "avant la pause",
    "break — walk a little": "pause — marchez un peu",
    "paused": "en pause",
    "Lower background audio while dictating": "Réduire l'audio de fond pendant la dictée",
    "Lowers the speaker/headphone volume while recording, then restores it. Playback keeps playing.": "Réduit le volume du haut-parleur/casque pendant l'enregistrement, puis le restaure. La lecture continue.",
    "Reduction": "Réduction",
    "Translate": "Traduire",
    "Dictation settings": "Réglages de dictée",
    "Meeting settings": "Réglages de réunion",
    "Audio file settings": "Réglages du fichier audio",
    "Speak settings": "Réglages de lecture",
    "Screenshot settings": "Réglages de capture",
    "Audio file cleanup": "Nettoyage audio",
    "Transcription": "Transcription",
    "Open recording": "Open recording",
    "Play the selected meeting's WAV file with the default app.": "Play the selected meeting's WAV file with the default app.",
    "Could not list the recording ({error}). Audio kept: {path}": "Could not list the recording ({error}). Audio kept: {path}",
    "The recording cannot be read: {path} ({error})": "The recording cannot be read: {path} ({error})",
    "The recording cannot be read: {path} (no audio)": "The recording cannot be read: {path} (no audio)", "The recording is cut off and is not listed as complete: {path}": "The recording is cut off and is not listed as complete: {path}",
    "Dictation is set to Instant transcription; this recording is transcribed with Batch transcription. To replay meetings live instead, choose Instant in the meeting's Transcription setting.": "Dictation is set to Instant transcription; this recording is transcribed with Batch transcription. To replay meetings live instead, choose Instant in the meeting's Transcription setting.",
    "Live transcription needs {want} Hz audio, the recording has {have} Hz.": "Live transcription needs {want} Hz audio, the recording has {have} Hz.",
    "Live slice {index}/{count} failed: {error}": "Live slice {index}/{count} failed: {error}",
    "Every stopped recording is kept, so a meeting can be retried with another engine from the Meeting tab. Only Cancel or Delete removes it.": "Every stopped recording is kept, so a meeting can be retried with another engine from the Meeting tab. Only Cancel or Delete removes it.",
    "Which engine turns the recording into text. This is not the minutes model above it. Same as dictation follows the dictation choice; a dictation Live choice falls back to Batch and says so. Local never uploads the audio: a local failure is reported, the cloud is not used instead.": "Which engine turns the recording into text. This is not the minutes model above it. Same as dictation follows the dictation choice; a dictation Live choice falls back to Batch and says so. Local never uploads the audio: a local failure is reported, the cloud is not used instead.",
    "{error}\n\nThe recording has been kept at {path}. Settings → Meeting can try again.": "{error}\n\nThe recording has been kept at {path}. Settings → Meeting can try again.",
}

_BR_IT = {
    "Break reminder": "Promemoria pause",
    "Stand up every 30 minutes: 25 min work + 5 min break.": "Alzati ogni 30 minuti: 25 min di lavoro + 5 min di pausa.",
    "Take regular breaks from the screen.": "Fai pause regolari dallo schermo.",
    "Remind me to stand up": "Ricordami di alzarmi",
    "Off by default; turn it on here or from the tray menu.": "Disattivato per impostazione predefinita; attivalo qui o dal menu della barra delle applicazioni.",
    "Work minutes": "Minuti di lavoro",
    "Break minutes": "Minuti di pausa",
    "Snooze minutes": "Minuti di rinvio",
    "How long to work before the reminder.": "Quanto lavorare prima del promemoria.",
    "How long the break lasts once you start it.": "Quanto dura la pausa una volta iniziata.",
    "How long snoozing postpones the reminder.": "Di quanto il rinvio posticipa il promemoria.",
    "Corner": "Angolo",
    "Timing": "Durate",
    "How long each part lasts, in minutes.": "Durata di ciascuna parte, in minuti.",
    "Position": "Posizione",
    "Where the small timer sits.": "Dove viene mostrato il timer.",
    "Where the small timer sits. Drag it anywhere; the position is kept.": "Dove viene mostrato il timer. Trascinalo dove vuoi; la posizione viene salvata.",
    "Time for a break": "È ora di una pausa",
    "Stand up and walk a little.": "Alzati e cammina un po'.",
    "Start the break": "Inizia la pausa",
    "Snooze {minutes} min": "Rinvia di {minutes} min",
    "Snooze 1 min": "Rinvia di 1 min",
    "Snooze 5 min": "Rinvia di 5 min",
    "Snooze 10 min": "Rinvia di 10 min",
    "Could not read the saved API keys, so nothing was saved. Reopen Settings and try again.": "Impossibile leggere le chiavi API salvate, quindi non è stato salvato nulla. Riapri le Impostazioni e riprova.",
    "Pause": "Sospendi",
    "Pause break timer": "Sospendi il timer",
    "Resume": "Riprendi",
    "until the break": "alla pausa",
    "break — walk a little": "pausa — cammina un po'",
    "paused": "in pausa",
    "Lower background audio while dictating": "Abbassa l'audio di sottofondo durante la dettatura",
    "Lowers the speaker/headphone volume while recording, then restores it. Playback keeps playing.": "Abbassa il volume di altoparlanti/cuffie durante la registrazione, poi lo ripristina. La riproduzione continua.",
    "Reduction": "Riduzione",
    "Translate": "Traduci",
    "Dictation settings": "Impostazioni dettatura",
    "Meeting settings": "Impostazioni riunione",
    "Audio file settings": "Impostazioni file audio",
    "Speak settings": "Impostazioni lettura",
    "Screenshot settings": "Impostazioni screenshot",
    "Audio file cleanup": "Pulizia audio",
    "Transcription": "Transcription",
    "Open recording": "Open recording",
    "Play the selected meeting's WAV file with the default app.": "Play the selected meeting's WAV file with the default app.",
    "Could not list the recording ({error}). Audio kept: {path}": "Could not list the recording ({error}). Audio kept: {path}",
    "The recording cannot be read: {path} ({error})": "The recording cannot be read: {path} ({error})",
    "The recording cannot be read: {path} (no audio)": "The recording cannot be read: {path} (no audio)", "The recording is cut off and is not listed as complete: {path}": "The recording is cut off and is not listed as complete: {path}",
    "Dictation is set to Instant transcription; this recording is transcribed with Batch transcription. To replay meetings live instead, choose Instant in the meeting's Transcription setting.": "Dictation is set to Instant transcription; this recording is transcribed with Batch transcription. To replay meetings live instead, choose Instant in the meeting's Transcription setting.",
    "Live transcription needs {want} Hz audio, the recording has {have} Hz.": "Live transcription needs {want} Hz audio, the recording has {have} Hz.",
    "Live slice {index}/{count} failed: {error}": "Live slice {index}/{count} failed: {error}",
    "Every stopped recording is kept, so a meeting can be retried with another engine from the Meeting tab. Only Cancel or Delete removes it.": "Every stopped recording is kept, so a meeting can be retried with another engine from the Meeting tab. Only Cancel or Delete removes it.",
    "Which engine turns the recording into text. This is not the minutes model above it. Same as dictation follows the dictation choice; a dictation Live choice falls back to Batch and says so. Local never uploads the audio: a local failure is reported, the cloud is not used instead.": "Which engine turns the recording into text. This is not the minutes model above it. Same as dictation follows the dictation choice; a dictation Live choice falls back to Batch and says so. Local never uploads the audio: a local failure is reported, the cloud is not used instead.",
    "{error}\n\nThe recording has been kept at {path}. Settings → Meeting can try again.": "{error}\n\nThe recording has been kept at {path}. Settings → Meeting can try again.",
}

_BR_PB = {
    "Break reminder": "Lembrete de pausa",
    "Stand up every 30 minutes: 25 min work + 5 min break.": "Levante-se a cada 30 minutos: 25 min de trabalho + 5 min de pausa.",
    "Take regular breaks from the screen.": "Faça pausas regulares da tela.",
    "Remind me to stand up": "Lembre-me de me levantar",
    "Off by default; turn it on here or from the tray menu.": "Desativado por padrão; ative aqui ou pelo menu da bandeja.",
    "Work minutes": "Minutos de trabalho",
    "Break minutes": "Minutos de pausa",
    "Snooze minutes": "Minutos de adiamento",
    "How long to work before the reminder.": "Quanto trabalhar antes do lembrete.",
    "How long the break lasts once you start it.": "Quanto dura a pausa depois de iniciada.",
    "How long snoozing postpones the reminder.": "Quanto o adiamento atrasa o lembrete.",
    "Corner": "Canto",
    "Timing": "Durações",
    "How long each part lasts, in minutes.": "Duração de cada parte, em minutos.",
    "Position": "Posição",
    "Where the small timer sits.": "Onde o temporizador aparece.",
    "Where the small timer sits. Drag it anywhere; the position is kept.": "Onde o temporizador aparece. Arraste para onde quiser; a posição é salva.",
    "Time for a break": "Hora de uma pausa",
    "Stand up and walk a little.": "Levante-se e caminhe um pouco.",
    "Start the break": "Começar a pausa",
    "Snooze {minutes} min": "Adiar {minutes} min",
    "Snooze 1 min": "Adiar 1 min",
    "Snooze 5 min": "Adiar 5 min",
    "Snooze 10 min": "Adiar 10 min",
    "Could not read the saved API keys, so nothing was saved. Reopen Settings and try again.": "Não foi possível ler as chaves de API salvas, então nada foi salvo. Reabra as Configurações e tente novamente.",
    "Pause": "Pausar",
    "Pause break timer": "Pausar temporizador",
    "Resume": "Continuar",
    "until the break": "para a pausa",
    "break — walk a little": "pausa — caminhe um pouco",
    "paused": "pausado",
    "Lower background audio while dictating": "Abaixar o áudio de fundo durante o ditado",
    "Lowers the speaker/headphone volume while recording, then restores it. Playback keeps playing.": "Abaixa o volume do alto-falante/fone durante a gravação e depois o restaura. A reprodução continua.",
    "Reduction": "Redução",
    "Translate": "Traduzir",
    "Dictation settings": "Ajustes de ditado",
    "Meeting settings": "Ajustes de reunião",
    "Audio file settings": "Ajustes de arquivo de áudio",
    "Speak settings": "Ajustes de leitura",
    "Screenshot settings": "Ajustes de captura de tela",
    "Audio file cleanup": "Limpeza de áudio",
    "Transcription": "Transcription",
    "Open recording": "Open recording",
    "Play the selected meeting's WAV file with the default app.": "Play the selected meeting's WAV file with the default app.",
    "Could not list the recording ({error}). Audio kept: {path}": "Could not list the recording ({error}). Audio kept: {path}",
    "The recording cannot be read: {path} ({error})": "The recording cannot be read: {path} ({error})",
    "The recording cannot be read: {path} (no audio)": "The recording cannot be read: {path} (no audio)", "The recording is cut off and is not listed as complete: {path}": "The recording is cut off and is not listed as complete: {path}",
    "Dictation is set to Instant transcription; this recording is transcribed with Batch transcription. To replay meetings live instead, choose Instant in the meeting's Transcription setting.": "Dictation is set to Instant transcription; this recording is transcribed with Batch transcription. To replay meetings live instead, choose Instant in the meeting's Transcription setting.",
    "Live transcription needs {want} Hz audio, the recording has {have} Hz.": "Live transcription needs {want} Hz audio, the recording has {have} Hz.",
    "Live slice {index}/{count} failed: {error}": "Live slice {index}/{count} failed: {error}",
    "Every stopped recording is kept, so a meeting can be retried with another engine from the Meeting tab. Only Cancel or Delete removes it.": "Every stopped recording is kept, so a meeting can be retried with another engine from the Meeting tab. Only Cancel or Delete removes it.",
    "Which engine turns the recording into text. This is not the minutes model above it. Same as dictation follows the dictation choice; a dictation Live choice falls back to Batch and says so. Local never uploads the audio: a local failure is reported, the cloud is not used instead.": "Which engine turns the recording into text. This is not the minutes model above it. Same as dictation follows the dictation choice; a dictation Live choice falls back to Batch and says so. Local never uploads the audio: a local failure is reported, the cloud is not used instead.",
    "{error}\n\nThe recording has been kept at {path}. Settings → Meeting can try again.": "{error}\n\nThe recording has been kept at {path}. Settings → Meeting can try again.",
}

_BR_NL = {
    "Break reminder": "Pauzeherinnering",
    "Stand up every 30 minutes: 25 min work + 5 min break.": "Sta elke 30 minuten op: 25 min werken + 5 min pauze.",
    "Take regular breaks from the screen.": "Neem regelmatig pauze van het scherm.",
    "Remind me to stand up": "Herinner me om op te staan",
    "Off by default; turn it on here or from the tray menu.": "Standaard uit; schakel hier of via het menu in het systeemvak in.",
    "Work minutes": "Werkminuten",
    "Break minutes": "Pauzeminuten",
    "Snooze minutes": "Uitstel (minuten)",
    "How long to work before the reminder.": "Hoe lang er voor de herinnering wordt gewerkt.",
    "How long the break lasts once you start it.": "Hoe lang de pauze duurt na de start.",
    "How long snoozing postpones the reminder.": "Hoe lang uitstel de herinnering vertraagt.",
    "Corner": "Hoek",
    "Timing": "Tijden",
    "How long each part lasts, in minutes.": "Hoe lang elk onderdeel duurt, in minuten.",
    "Position": "Positie",
    "Where the small timer sits.": "Waar de kleine timer staat.",
    "Where the small timer sits. Drag it anywhere; the position is kept.": "Waar de kleine timer staat. Sleep hem waarheen je wilt; de positie wordt bewaard.",
    "Time for a break": "Tijd voor een pauze",
    "Stand up and walk a little.": "Sta op en loop een stukje.",
    "Start the break": "Start de pauze",
    "Snooze {minutes} min": "{minutes} min uitstellen",
    "Snooze 1 min": "1 min uitstellen",
    "Snooze 5 min": "5 min uitstellen",
    "Snooze 10 min": "10 min uitstellen",
    "Could not read the saved API keys, so nothing was saved. Reopen Settings and try again.": "De opgeslagen API-sleutels konden niet worden gelezen, dus er is niets opgeslagen. Open Instellingen opnieuw en probeer het nogmaals.",
    "Pause": "Pauzeren",
    "Pause break timer": "Pauzetimer pauzeren",
    "Resume": "Hervatten",
    "until the break": "tot de pauze",
    "break — walk a little": "pauze — loop een stukje",
    "paused": "gepauzeerd",
    "Lower background audio while dictating": "Achtergrondgeluid zachter zetten tijdens het dicteren",
    "Lowers the speaker/headphone volume while recording, then restores it. Playback keeps playing.": "Verlaagt het luidspreker-/hoofdtelefoonvolume tijdens de opname en herstelt het daarna. Het afspelen gaat door.",
    "Reduction": "Reductie",
    "Translate": "Vertalen",
    "Dictation settings": "Dicteerinstellingen",
    "Meeting settings": "Vergaderinstellingen",
    "Audio file settings": "Audiobestandsinstellingen",
    "Speak settings": "Voorleesinstellingen",
    "Screenshot settings": "Schermopname-instellingen",
    "Audio file cleanup": "Audio-opschoning",
    "Transcription": "Transcription",
    "Open recording": "Open recording",
    "Play the selected meeting's WAV file with the default app.": "Play the selected meeting's WAV file with the default app.",
    "Could not list the recording ({error}). Audio kept: {path}": "Could not list the recording ({error}). Audio kept: {path}",
    "The recording cannot be read: {path} ({error})": "The recording cannot be read: {path} ({error})",
    "The recording cannot be read: {path} (no audio)": "The recording cannot be read: {path} (no audio)", "The recording is cut off and is not listed as complete: {path}": "The recording is cut off and is not listed as complete: {path}",
    "Dictation is set to Instant transcription; this recording is transcribed with Batch transcription. To replay meetings live instead, choose Instant in the meeting's Transcription setting.": "Dictation is set to Instant transcription; this recording is transcribed with Batch transcription. To replay meetings live instead, choose Instant in the meeting's Transcription setting.",
    "Live transcription needs {want} Hz audio, the recording has {have} Hz.": "Live transcription needs {want} Hz audio, the recording has {have} Hz.",
    "Live slice {index}/{count} failed: {error}": "Live slice {index}/{count} failed: {error}",
    "Every stopped recording is kept, so a meeting can be retried with another engine from the Meeting tab. Only Cancel or Delete removes it.": "Every stopped recording is kept, so a meeting can be retried with another engine from the Meeting tab. Only Cancel or Delete removes it.",
    "Which engine turns the recording into text. This is not the minutes model above it. Same as dictation follows the dictation choice; a dictation Live choice falls back to Batch and says so. Local never uploads the audio: a local failure is reported, the cloud is not used instead.": "Which engine turns the recording into text. This is not the minutes model above it. Same as dictation follows the dictation choice; a dictation Live choice falls back to Batch and says so. Local never uploads the audio: a local failure is reported, the cloud is not used instead.",
    "{error}\n\nThe recording has been kept at {path}. Settings → Meeting can try again.": "{error}\n\nThe recording has been kept at {path}. Settings → Meeting can try again.",
}

# Pending rollout translation: English source kept, UI falls back to English.
_BR_PENDING = {
    "Break reminder": "Break reminder",
    "Stand up every 30 minutes: 25 min work + 5 min break.": "Stand up every 30 minutes: 25 min work + 5 min break.",
    "Take regular breaks from the screen.": "Take regular breaks from the screen.",
    "Remind me to stand up": "Remind me to stand up",
    "Off by default; turn it on here or from the tray menu.": "Off by default; turn it on here or from the tray menu.",
    "Work minutes": "Work minutes",
    "Break minutes": "Break minutes",
    "Snooze minutes": "Snooze minutes",
    "How long to work before the reminder.": "How long to work before the reminder.",
    "How long the break lasts once you start it.": "How long the break lasts once you start it.",
    "How long snoozing postpones the reminder.": "How long snoozing postpones the reminder.",
    "Corner": "Corner",
    "Timing": "Timing",
    "How long each part lasts, in minutes.": "How long each part lasts, in minutes.",
    "Position": "Position",
    "Where the small timer sits.": "Where the small timer sits.",
    "Where the small timer sits. Drag it anywhere; the position is kept.": "Where the small timer sits. Drag it anywhere; the position is kept.",
    "Time for a break": "Time for a break",
    "Stand up and walk a little.": "Stand up and walk a little.",
    "Start the break": "Start the break",
    "Snooze {minutes} min": "Snooze {minutes} min",
    "Snooze 1 min": "Snooze 1 min",
    "Snooze 5 min": "Snooze 5 min",
    "Snooze 10 min": "Snooze 10 min",
    "Could not read the saved API keys, so nothing was saved. Reopen Settings and try again.": "Could not read the saved API keys, so nothing was saved. Reopen Settings and try again.",
    "Pause": "Pause",
    "Pause break timer": "Pause break timer",
    "Resume": "Resume",
    "until the break": "until the break",
    "break — walk a little": "break — walk a little",
    "paused": "paused",
    "Lower background audio while dictating": "Lower background audio while dictating",
    "Lowers the speaker/headphone volume while recording, then restores it. Playback keeps playing.": "Lowers the speaker/headphone volume while recording, then restores it. Playback keeps playing.",
    "Reduction": "Reduction",
    "Translate": "Translate",
    "Dictation settings": "Dictation settings",
    "Meeting settings": "Meeting settings",
    "Audio file settings": "Audio file settings",
    "Speak settings": "Speak settings",
    "Screenshot settings": "Screenshot settings",
    "Audio file cleanup": "Audio file cleanup",
    "Transcription": "Transcription",
    "Open recording": "Open recording",
    "Play the selected meeting's WAV file with the default app.": "Play the selected meeting's WAV file with the default app.",
    "Could not list the recording ({error}). Audio kept: {path}": "Could not list the recording ({error}). Audio kept: {path}",
    "The recording cannot be read: {path} ({error})": "The recording cannot be read: {path} ({error})",
    "The recording cannot be read: {path} (no audio)": "The recording cannot be read: {path} (no audio)", "The recording is cut off and is not listed as complete: {path}": "The recording is cut off and is not listed as complete: {path}",
    "Dictation is set to Instant transcription; this recording is transcribed with Batch transcription. To replay meetings live instead, choose Instant in the meeting's Transcription setting.": "Dictation is set to Instant transcription; this recording is transcribed with Batch transcription. To replay meetings live instead, choose Instant in the meeting's Transcription setting.",
    "Live transcription needs {want} Hz audio, the recording has {have} Hz.": "Live transcription needs {want} Hz audio, the recording has {have} Hz.",
    "Live slice {index}/{count} failed: {error}": "Live slice {index}/{count} failed: {error}",
    "Every stopped recording is kept, so a meeting can be retried with another engine from the Meeting tab. Only Cancel or Delete removes it.": "Every stopped recording is kept, so a meeting can be retried with another engine from the Meeting tab. Only Cancel or Delete removes it.",
    "Which engine turns the recording into text. This is not the minutes model above it. Same as dictation follows the dictation choice; a dictation Live choice falls back to Batch and says so. Local never uploads the audio: a local failure is reported, the cloud is not used instead.": "Which engine turns the recording into text. This is not the minutes model above it. Same as dictation follows the dictation choice; a dictation Live choice falls back to Batch and says so. Local never uploads the audio: a local failure is reported, the cloud is not used instead.",
    "{error}\n\nThe recording has been kept at {path}. Settings → Meeting can try again.": "{error}\n\nThe recording has been kept at {path}. Settings → Meeting can try again.",
}

# Per-language tables. English is the source language: no table needed,
# t() returns the source text. Every other language maps source -> translation.
# Tables filled in beyond Turkish are added by the 13-language rollout;
# a missing entry falls back to English at runtime (and fails release gate A).
def _merge(*parts):
    m = {}
    for p in parts:
        m.update(p or {})
    return m


TR.update({
    "Search WordArc and model caches first, then user folders and local drives. Choose a model; shared files stay in place.": "Önce WordArc ve model önbellekleri, ardından kullanıcı klasörleri ve yerel diskler taranır. Modelinizi seçin; ortak dosyalar yerinde kalır.",
    "Disconnect this shared model? Its files stay available to other applications.": "Bu ortak modelin bağlantısı kaldırılsın mı? Dosyalar diğer uygulamalar için yerinde kalır.",
})

TR.update({
    # Break reminder (small stand-up helper, no sound/stats in scope).
    "Break reminder": "Mola hatırlatıcısı",
    "Stand up every 30 minutes: 25 min work + 5 min break.": "Her 30 dakikada bir ayağa kalk: 25 dk çalışma + 5 dk mola.",
    "Take regular breaks from the screen.": "Ekrandan düzenli mola ver.",
    "Remind me to stand up": "Ayağa kalkmamı hatırlat",
    "Off by default; turn it on here or from the tray menu.": "Varsayılan kapalı; buradan veya tepsi menüsünden açılır.",
    "Work minutes": "Çalışma süresi (dk)",
    "Break minutes": "Mola süresi (dk)",
    "Snooze minutes": "Erteleme süresi (dk)",
    "How long to work before the reminder.": "Hatırlatmadan önce ne kadar çalışılacağı.",
    "How long the break lasts once you start it.": "Başlatınca molanın ne kadar süreceği.",
    "How long snoozing postpones the reminder.": "Ertelemenin hatırlatmayı ne kadar geciktireceği.",
    "Corner": "Köşe",
    "Timing": "Süreler",
    "How long each part lasts, in minutes.": "Her bölümün dakika olarak süresi.",
    "Position": "Konum",
    "Where the small timer sits.": "Küçük sayacın durduğu yer.",
    "Where the small timer sits. Drag it anywhere; the position is kept.": "Küçük sayacın durduğu köşe. Sürüklenebilir; konumu saklanır.",
    "Time for a break": "Mola zamanı",
    "Stand up and walk a little.": "Ayağa kalk ve biraz yürü.",
    "Start the break": "Molayı başlat",
    "Snooze {minutes} min": "{minutes} dk ertele",
    "Snooze 1 min": "1 dk ertele",
    "Snooze 5 min": "5 dk ertele",
    "Snooze 10 min": "10 dk ertele",
    "Pause": "Duraklat",
    "Pause break timer": "Mola sayacını duraklat",
    "Resume": "Sürdür",
    "until the break": "molaya kaldı",
    "break — walk a little": "mola — biraz yürü",
    "paused": "duraklatıldı",
    "Could not read the saved API keys, so nothing was saved. Reopen Settings and try again.": "Kayıtlı API anahtarları okunamadı, hiçbir şey kaydedilmedi. Ayarlar'ı yeniden açıp tekrar deneyin.",
    # Dictation background ducking.
    "Lower background audio while dictating": "Dikte sırasında arka plan sesini kıs",
    "Lowers the speaker/headphone volume while recording, then restores it. Playback keeps playing.": "Kayıt sırasında hoparlör/kulaklık sesini kısar, sonra geri yükler. Çalma devam eder.",
    "Reduction": "Azaltma",
    # Selection bar single-word tooltips (also used on small buttons/titles).
    "Translate": "Çevir",
    # Tool workspace settings entries (each opens related settings sections).
    "Dictation settings": "Dikte ayarları",
    "Meeting settings": "Toplantı ayarları",
    "Audio file settings": "Ses dosyası ayarları",
    "Speak settings": "Seslendirme ayarları",
    "Screenshot settings": "Ekran görüntüsü ayarları",
    "Audio file cleanup": "Ses dosyası temizliği",
})


TABLES = {
    "tr": TR,
    "de": _merge(_DE1, _DE2, _DE3, _DE4, _DE5, _DE6, _DE7, _BR_DE),
    "es": _merge(_ES1, _ES2, _ES3, _ES4, _ES5, _ES6, _ES7, _BR_ES),
    "fr": _merge(_FR1, _FR2, _FR3, _FR4, _FR5, _FR6, _FR7, _BR_FR),
    "it": _merge(_IT1, _IT2, _IT3, _IT4, _IT5, _IT6, _IT7, _BR_IT),
    "pt-BR": _merge(_PB1, _PB2, _PB3, _PB4, _PB5, _PB6, _PB7, _BR_PB),
    "ru": _merge(_RU1, _RU2, _RU3, _RU4, _RU5, _RU6, _RU7, _BR_PENDING),
    "pl": _merge(_PL1, _PL2, _PL3, _PL4, _PL5, _PL6, _PL7, _BR_PENDING),
    "nl": _merge(_NL1, _NL2, _NL3, _NL4, _NL5, _NL6, _NL7, _BR_NL),
    "zh-CN": _merge(_ZH1, _ZH2, _ZH3, _ZH4, _ZH5, _ZH6, _ZH7, _BR_PENDING),
    "ja": _merge(_JA1, _JA2, _JA3, _JA4, _JA5, _JA6, _JA7, _BR_PENDING),
    "ko": _merge(_KO1, _KO2, _KO3, _KO4, _KO5, _KO6, _KO7, _BR_PENDING),
}

for _code, (_break_title, _end_break, _snooze) in {
    "tr": ("Mola", "Molayı bitir", "Ertele"),
    "de": ("Pause", "Pause beenden", "Später"),
    "es": ("Pausa", "Terminar la pausa", "Posponer"),
    "fr": ("Pause", "Terminer la pause", "Reporter"),
    "it": ("Pausa", "Termina la pausa", "Rinvia"),
    "pt-BR": ("Pausa", "Encerrar a pausa", "Adiar"),
    "ru": ("Перерыв", "Завершить перерыв", "Отложить"),
    "pl": ("Przerwa", "Zakończ przerwę", "Odłóż"),
    "nl": ("Pauze", "Pauze beëindigen", "Uitstellen"),
    "zh-CN": ("休息", "结束休息", "稍后"),
    "ja": ("休憩", "休憩を終了", "あとで"),
    "ko": ("휴식", "휴식 끝내기", "미루기"),
}.items():
    TABLES[_code].update({"Break": _break_title, "End the break": _end_break,
                          "Snooze": _snooze})

for _code, _message in {
    "tr": "WordArc ayarları güvenle kurtaramadı. Mevcut dosyalar korundu.",
    "de": "WordArc konnte die Einstellungen nicht sicher wiederherstellen. Die vorhandenen Dateien wurden beibehalten.",
    "es": "WordArc no pudo recuperar los ajustes de forma segura. Se conservaron los archivos existentes.",
    "fr": "WordArc n’a pas pu restaurer les paramètres en toute sécurité. Les fichiers existants ont été conservés.",
    "it": "WordArc non ha potuto recuperare le impostazioni in sicurezza. I file esistenti sono stati conservati.",
    "pt-BR": "O WordArc não conseguiu recuperar as configurações com segurança. Os arquivos existentes foram preservados.",
    "ru": "WordArc не смог безопасно восстановить настройки. Существующие файлы сохранены.",
    "pl": "WordArc nie mógł bezpiecznie odzyskać ustawień. Istniejące pliki zachowano.",
    "nl": "WordArc kon de instellingen niet veilig herstellen. De bestaande bestanden zijn behouden.",
    "zh-CN": "WordArc 无法安全恢复设置。现有文件已保留。",
    "ja": "WordArc は設定を安全に復元できませんでした。既存のファイルは保持されています。",
    "ko": "WordArc가 설정을 안전하게 복구하지 못했습니다. 기존 파일은 보존되었습니다.",
}.items():
    TABLES[_code]["WordArc could not recover the settings safely. Existing files were kept."] = _message

for _code, (_preparing, _kept, _live_failed) in {
    "tr": ("Hazırlanıyor…",
           "Ses kurtarıldı: {path}. {tab} bölümünden yeniden işleyin.",
           "Canlı ses kaydedilemedi: {error}"),
    "de": ("Wird vorbereitet…",
           "Audio gespeichert: {path}. Über {tab} erneut verarbeiten.",
           "Live-Audio konnte nicht gespeichert werden: {error}"),
    "es": ("Preparando…",
           "Audio guardado: {path}. Reprocésalo desde {tab}.",
           "No se pudo guardar el audio en directo: {error}"),
    "fr": ("Préparation…",
           "Audio conservé : {path}. Retraitez-le depuis {tab}.",
           "Impossible d’enregistrer l’audio en direct : {error}"),
    "it": ("Preparazione…",
           "Audio salvato: {path}. Rielaboralo da {tab}.",
           "Impossibile salvare l’audio dal vivo: {error}"),
    "pt-BR": ("Preparando…",
              "Áudio salvo: {path}. Reprocesse em {tab}.",
              "Não foi possível salvar o áudio ao vivo: {error}"),
    "ru": ("Подготовка…",
           "Аудио сохранено: {path}. Повторите обработку из {tab}.",
           "Не удалось сохранить живое аудио: {error}"),
    "pl": ("Przygotowywanie…",
           "Zapisano dźwięk: {path}. Przetwórz ponownie z {tab}.",
           "Nie można zapisać dźwięku na żywo: {error}"),
    "nl": ("Voorbereiden…",
           "Audio bewaard: {path}. Opnieuw verwerken via {tab}.",
           "Kon live-audio niet opslaan: {error}"),
    "zh-CN": ("准备中…",
              "音频已保留：{path}。请从{tab}重新处理。",
              "无法保存直播音频：{error}"),
    "ja": ("準備中…",
           "音声を保存しました：{path}。{tab}から再処理してください。",
           "ライブ音声を保存できませんでした：{error}"),
    "ko": ("준비 중…",
           "오디오 보관됨: {path}. {tab}에서 다시 처리하세요.",
           "실시간 오디오를 저장하지 못했습니다: {error}"),
}.items():
    TABLES[_code].update({
        "Preparing…": _preparing,
        "Audio kept: {path}. Reprocess it from {tab}.": _kept,
        "Could not save the live audio: {error}": _live_failed,
    })
