# CLAUDE.md

## Oturum başlangıcı/bitişi kuralı

Her oturum `docs/architecture/OPEN_ITEMS.md`'yi okuyarak başlar (açık PR'lar,
bekleyen sorular, kapanmış maddeler orada tutulur — oturumlar arası context
kaybını önlemek için). Her iş biriminin sonunda (commit/PR açmadan önce) bu
dosya güncellenir: tamamlanan/durumu değişen maddeler işaretlenir, yeni bulunan
açık iş eklenir.

## Git disiplini

`main`'e doğrudan push yok (doküman değişiklikleri dahil) — branch + PR, merge
kullanıcının ayrı onayıyla. `gh auth setup-git` ile kimlik doğrulaması; token
URL veya komut içinde geçirilmez.
