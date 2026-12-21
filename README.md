# Oto Tıklayıcı v1.5

## GitHub üzerinden derleme

Bu klasörün içeriğini GitHub deposunun köküne yükleyin. `.github` klasörünü de dahil edin.
Actions sekmesinde Build v1.5 iş akışını Run workflow ile başlatın.
İş tamamlanınca Windows EXE ve macOS DMG dosyalarını Artifacts bölümünden indirin.

## Yerel derleme

Python 3.13 ve internet bağlantısı gerekir.

macOS üzerinde `bash build_mac.sh` çalıştırın.
Windows üzerinde PowerShell ile `./build_windows.ps1` çalıştırın.
Dosyalar `dist` klasörüne yazılır. Windows EXE Windows üzerinde derlenir.

## Kullanım notları

macOS ve Windows üzerinde kısayollar uygulama odağından bağımsız çalışacak şekilde ayarlanmıştır. macOS üzerinde gerekli sistem izinlerini verin. Fare hareketi tıklamaları durdurmaz. İsteğe bağlı sayı ve süre sınırları etkinse bu sınırlar da geçerlidir.
Durdurma tuşu tıklamaları durdurur ve tutulan tuşu bırakır. Tuşu atarken onay penceresini kullanın.
macOS uygulaması yerel ad-hoc imza kullanır. Genel dağıtım için Apple Developer ID imzası ve noter onayı ayrıca gerekir.
