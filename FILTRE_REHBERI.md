# Kırmızı filtre modu – hızlı rehber

## Mantık
Projektörün çizdiği her şeyde kırmızı = 0 (arka plan, hedefler, yazılar). Kameranın önündeki kırmızı cam sadece kırmızı ışığı
geçirir, bu yüzden kamera görüntüsü **siyah** olur; tek parlak şey lazerdir. Kamera görüntüsünün kararması artık hata değil, amaçtır.
Arka plan rengi: kırmızısı 0 olan herhangi bir renk olabilir (`game/settings.py` → `filter` paleti).

## Ayarlar (`game/settings.py`)
- `CAMERA_FILTER = "red"` filtre takılıyken, `"none"` filtresiz (eski sistem).
- `FILTER_EXPOSURE_US`, `FILTER_GAIN`: başlangıç değerleri. Oyun pozlamayı ilk turda kendisi ölçüp sabitler.
- `FILTER_HIT_TOLERANCE` (px): isabet payı. Lazer hedefin kenarında hep ıskalıyorsa artır.
- `LASER_CONFIRM_FRAMES`: 2 = lazer 2 karede üst üste görülmeli (tek karelik parlamaları eler). 1 = kapalı.

## Sahada sıra
1. Kırmızı camı lensin önüne tak, kamerayı ekrana sabitle (hareket ederse K ile yeniden kalibre et).
2. Önce `python -m tools.filter_check` çalıştır: lazer kapalıyken `background` < ~20 ve `peak` < ~60, lazer duvardayken `peak` 255 ve `laser seen` ~%100 olmalı.
   `[` `]` pozlamayı değiştirir.
3. `python -m game.main`. İlk turda: kırmızı tam ekran (pozlama ölçümü, ~3 sn) ve 9 kırmızı nokta (kalibrasyon, ~5 sn). Sonuç `calibration.json`'a kaydolur.
4. Oyun içinde: D = dedektör görünümü, V = kamera önizlemesi, K = pozlama + kalibrasyonu yenile.

## Sorun giderme
- `camera sees too much red` uyarısı: filtre takılı değil / projektör siyahta kırmızı sızdırıyor / pozlama yüksek → K.
- `Filter set-up FAILED`: kamera hiç kırmızı görmüyor (filtre kırmızı mı? projektör açık mı? kamera ekrana bakıyor mu?).
- `Screen calibration failed`: pozlama adımının çıktısına bak, kamera ekranın tamamını görmeli.
- Lazer görünüyor ama isabet yanlış yerde: K ile yeniden kalibre et, kamera/projektör oynamış olabilir.
- Hâlâ sahte lazer: odada ekrana yansıyan sabit kırmızı LED/ışık olabilir → örtün; D ile ne gördüğüne bak.
