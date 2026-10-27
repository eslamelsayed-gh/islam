// اختبار نزاهة المصحف — يُشغَّل في كل بناء ويوقفه عند أي نقص أو خلل.
// يفحص: 114 سورة، 6236 آية، تسلسل الآيات، سلامة النص والترميز، الصفحات والأجزاء،
// تفسير السعدي، وصحة فهارس الوصول السريع في VerseData.
import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:islam_app/core/utils/arabic.dart';
import 'package:islam_app/data/quran_texts.dart';
import 'package:islam_app/data/sample_data.dart';

/// عدد آيات كل سورة (رواية حفص — العدّ الكوفي). مرجع مستقل عن فهرس التطبيق.
const List<int> kExpectedAyahCounts = [
  7, 286, 200, 176, 120, 165, 206, 75, 129, 109, 123, 111, 43, 52, 99, 128, 111, 110,
  98, 135, 112, 78, 118, 64, 77, 227, 93, 88, 69, 60, 34, 30, 73, 54, 45, 83, 182, 88,
  75, 85, 54, 53, 89, 59, 37, 35, 38, 29, 18, 45, 60, 49, 62, 55, 78, 96, 29, 22, 24,
  13, 14, 11, 11, 18, 12, 12, 30, 52, 52, 44, 28, 28, 20, 56, 40, 31, 50, 40, 46, 42,
  29, 19, 36, 25, 22, 17, 19, 26, 30, 20, 15, 21, 11, 8, 8, 19, 5, 8, 8, 11, 11, 8, 3,
  9, 5, 4, 7, 3, 6, 3, 5, 4, 5, 6,
];

const int kExpectedTotal = 6236;
const int kExpectedPages = 604;
const int kExpectedJuz = 30;

/// نصوص مرجعية منقولة حرفياً من المصدر الرسمي (الرسم العثماني).
const Map<String, String> kKnownVerses = {
  '1:1': 'بِسْمِ ٱللَّهِ ٱلرَّحْمَـٰنِ ٱلرَّحِيمِ',
  '1:2': 'ٱلْحَمْدُ لِلَّهِ رَبِّ ٱلْعَـٰلَمِينَ',
  '1:7': 'صِرَٰطَ ٱلَّذِينَ أَنْعَمْتَ عَلَيْهِمْ غَيْرِ ٱلْمَغْضُوبِ عَلَيْهِمْ وَلَا ٱلضَّآلِّينَ',
  '2:2': 'ذَٰلِكَ ٱلْكِتَـٰبُ لَا رَيْبَ ۛ فِيهِ ۛ هُدًى لِّلْمُتَّقِينَ',
  '112:1': 'قُلْ هُوَ ٱللَّهُ أَحَدٌ',
  '112:2': 'ٱللَّهُ ٱلصَّمَدُ',
  '112:3': 'لَمْ يَلِدْ وَلَمْ يُولَدْ',
  '112:4': 'وَلَمْ يَكُن لَّهُۥ كُفُوًا أَحَدٌۢ',
  '113:1': 'قُلْ أَعُوذُ بِرَبِّ ٱلْفَلَقِ',
  '114:1': 'قُلْ أَعُوذُ بِرَبِّ ٱلنَّاسِ',
  '114:6': 'مِنَ ٱلْجِنَّةِ وَٱلنَّاسِ',
  '108:1': 'إِنَّآ أَعْطَيْنَـٰكَ ٱلْكَوْثَرَ',
  '103:1': 'وَٱلْعَصْرِ',
};

/// حروف عربية + مسافة فقط (بلا لاتينية، أرقام، رموز، أو حروف استبدال).
final RegExp _allowedText = RegExp(
    r'^[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF ]+$');
final RegExp _baseLetter = RegExp(r'[\u0621-\u063A\u0641-\u064A\u0671]');
final RegExp _htmlTag = RegExp(r'</?[A-Za-z][^>]*>');
final RegExp _combiningFirst = RegExp(r'^[\u0610-\u061A\u064B-\u065F\u0670\u06D6-\u06ED]');

String _fmt(List<String> problems) =>
    '${problems.length} مشكلة:\n${problems.take(40).join('\n')}';

/// يتحقق أن الملف UTF-8 سليم بلا BOM ولا حرف استبدال، ويعيد نصّه.
String _readValidUtf8(String path) {
  final f = File(path);
  expect(f.existsSync(), isTrue, reason: 'الملف غير موجود: $path');
  final bytes = f.readAsBytesSync();
  expect(bytes.length, greaterThan(3), reason: 'الملف فارغ: $path');
  expect(bytes.sublist(0, 3), isNot(equals(<int>[0xEF, 0xBB, 0xBF])),
      reason: 'الملف يبدأ بـ BOM: $path');
  late final String text;
  try {
    text = utf8.decode(bytes); // يرمي FormatException عند أي بايتات فاسدة
  } on FormatException catch (e) {
    fail('ترميز UTF-8 فاسد في $path: $e');
  }
  expect(text.contains('\uFFFD'), isFalse,
      reason: 'يحتوي حرف الاستبدال U+FFFD (ترميز تالف): $path');
  return text;
}

void main() {
  final maxMissingTafsir =
      int.tryParse(Platform.environment['TAFSIR_MAX_MISSING'] ?? '') ?? 0;

  group('المرجع الداخلي للاختبار', () {
    test('114 سورة ومجموعها 6236', () {
      expect(kExpectedAyahCounts.length, 114);
      expect(kExpectedAyahCounts.reduce((a, b) => a + b), kExpectedTotal);
    });
  });

  group('فهرس السور SurahData', () {
    test('114 سورة متسلسلة وأعداد آياتها مطابقة للمرجع', () {
      final problems = <String>[];
      if (SurahData.list.length != 114) {
        problems.add('عدد السور ${SurahData.list.length} ≠ 114');
      }
      for (var i = 0; i < SurahData.list.length && i < 114; i++) {
        final s = SurahData.list[i];
        if (s.id != i + 1) problems.add('ترتيب: الفهرس ${i + 1} يحمل id=${s.id}');
        if (s.ayahCount != kExpectedAyahCounts[i]) {
          problems.add('سورة ${i + 1} (${s.nameAr}): ${s.ayahCount} ≠ ${kExpectedAyahCounts[i]}');
        }
      }
      expect(problems, isEmpty, reason: _fmt(problems));
    });

    test('أول سورة الفاتحة وآخرها الناس', () {
      expect(SurahData.list.first.nameAr, 'الفاتحة');
      expect(SurahData.list.last.nameAr, 'الناس');
    });
  });

  group('نصوص الآيات kQuranVerses', () {
    test('العدد الكلي = 6236', () {
      expect(kQuranVerses.length, kExpectedTotal,
          reason: 'المصحف ناقص! شغّل tool/generate_quran_data.py');
      expect(kQuranVerseCount, kExpectedTotal);
    });

    test('كل سورة كاملة وبتسلسل 1..n دون ثغرات أو تكرار وبالترتيب المصحفي', () {
      final problems = <String>[];
      final bySurah = <int, List<int>>{};
      QuranVerse? prev;
      for (final v in kQuranVerses) {
        bySurah.putIfAbsent(v.surah, () => <int>[]).add(v.ayah);
        if (prev != null &&
            (v.surah < prev.surah || (v.surah == prev.surah && v.ayah <= prev.ayah))) {
          problems.add('ترتيب خاطئ عند ${prev.key} ← ${v.key}');
        }
        prev = v;
      }
      for (var s = 1; s <= 114; s++) {
        final got = bySurah[s] ?? const <int>[];
        final want = kExpectedAyahCounts[s - 1];
        if (got.length != want) {
          problems.add('سورة $s: ${got.length} آية من $want');
          continue;
        }
        for (var i = 0; i < want; i++) {
          if (got[i] != i + 1) {
            problems.add('سورة $s: الموضع ${i + 1} يحمل الآية ${got[i]}');
            break;
          }
        }
      }
      for (final s in bySurah.keys) {
        if (s < 1 || s > 114) problems.add('رقم سورة غير صالح: $s');
      }
      expect(problems, isEmpty, reason: _fmt(problems));
    });

    test('سلامة كل نص: غير فارغ، عربي فقط، بلا U+FFFD ولا وسوم ولا مسافات زائدة', () {
      final problems = <String>[];
      for (final v in kQuranVerses) {
        final t = v.text;
        final k = v.key;
        if (t.isEmpty) {
          problems.add('$k: نص فارغ');
          continue;
        }
        if (t != t.trim()) problems.add('$k: مسافات زائدة في الطرفين');
        if (t.contains('  ')) problems.add('$k: مسافتان متتاليتان');
        if (t.contains('\uFFFD')) problems.add('$k: حرف الاستبدال U+FFFD');
        if (_htmlTag.hasMatch(t)) problems.add('$k: وسوم HTML');
        if (!_allowedText.hasMatch(t)) {
          final bad = t.runes
              .where((r) => !_allowedText.hasMatch(String.fromCharCode(r)))
              .toSet()
              .map((r) => 'U+${r.toRadixString(16).toUpperCase().padLeft(4, '0')}')
              .join(' ');
          problems.add('$k: أحرف غير عربية $bad');
        }
        if (!_baseLetter.hasMatch(t)) problems.add('$k: لا حرف عربي أساسي');
        if (_combiningFirst.hasMatch(t)) problems.add('$k: يبدأ بعلامة تشكيل');
      }
      expect(problems, isEmpty, reason: _fmt(problems));
    });

    test('الصفحات 1..604 والأجزاء 1..30 غير متناقصة وتغطي المصحف كله', () {
      final problems = <String>[];
      var prevPage = 0, prevJuz = 0;
      final pages = <int>{}, juz = <int>{};
      for (final v in kQuranVerses) {
        if (v.page < 1 || v.page > kExpectedPages) problems.add('${v.key}: صفحة ${v.page}');
        if (v.juz < 1 || v.juz > kExpectedJuz) problems.add('${v.key}: جزء ${v.juz}');
        if (v.page < prevPage) problems.add('${v.key}: الصفحة ${v.page} < $prevPage');
        if (v.juz < prevJuz) problems.add('${v.key}: الجزء ${v.juz} < $prevJuz');
        prevPage = v.page;
        prevJuz = v.juz;
        pages.add(v.page);
        juz.add(v.juz);
      }
      if (kQuranVerses.isNotEmpty) {
        if (kQuranVerses.first.page != 1) problems.add('أول آية ليست في الصفحة 1');
        if (kQuranVerses.last.page != kExpectedPages) {
          problems.add('آخر آية ليست في الصفحة $kExpectedPages');
        }
      }
      for (var p = 1; p <= kExpectedPages; p++) {
        if (!pages.contains(p)) problems.add('الصفحة $p بلا آيات');
      }
      for (var j = 1; j <= kExpectedJuz; j++) {
        if (!juz.contains(j)) problems.add('الجزء $j بلا آيات');
      }
      expect(problems, isEmpty, reason: _fmt(problems));
    });

    test('أول صفحة لكل سورة تطابق startPage في فهرس السور', () {
      final problems = <String>[];
      final first = <int, int>{};
      for (final v in kQuranVerses) {
        if (v.ayah == 1) first[v.surah] = v.page;
      }
      for (final s in SurahData.list) {
        if (first[s.id] != s.startPage) {
          problems.add('سورة ${s.id} (${s.nameAr}): الفهرس ${s.startPage} ≠ الفعلي ${first[s.id]}');
        }
      }
      expect(problems, isEmpty, reason: _fmt(problems));
    });

    test('آيات مرجعية مطابقة حرفياً للمصدر', () {
      final byKey = {for (final v in kQuranVerses) v.key: v.text};
      final problems = <String>[];
      kKnownVerses.forEach((k, t) {
        if (byKey[k] != t) problems.add('$k: النص لا يطابق المرجع');
      });
      expect(problems, isEmpty, reason: _fmt(problems));
    });

    test('«الم» (البقرة 1) والبسملة (الفاتحة 1) وخاتمة الناس موجودة', () {
      final keys = kQuranVerses.map((v) => v.key).toSet();
      expect(keys.contains('2:1'), isTrue, reason: 'البقرة 1 مفقودة');
      expect(keys.contains('1:1'), isTrue);
      expect(keys.contains('114:6'), isTrue);
      expect(keys.contains('2:286'), isTrue);
    });
  });

  group('الترميز UTF-8 للملفات المولَّدة', () {
    test('quran_texts.dart', () => _readValidUtf8('lib/data/quran_texts.dart'));
    test('tafsir_saadi.json', () => _readValidUtf8('assets/data/tafsir_saadi.json'));
  });

  group('تفسير السعدي', () {
    late Map<String, dynamic> data;

    setUpAll(() {
      final text = _readValidUtf8('assets/data/tafsir_saadi.json');
      data = jsonDecode(text) as Map<String, dynamic>;
    });

    test('تغطية كل الآيات (الحد المسموح للنقص: $maxMissingTafsir)', () {
      final missing = <String>[];
      for (final v in kQuranVerses) {
        final t = data[v.key];
        if (t is! String || t.trim().isEmpty) missing.add(v.key);
      }
      expect(missing.length, lessThanOrEqualTo(maxMissingTafsir),
          reason: 'تفسير ناقص لـ ${missing.length} آية، أمثلة: ${missing.take(15).toList()}');
    });

    test('لا مفاتيح لا تقابل آيات، والنصوص نظيفة', () {
      final keys = kQuranVerses.map((v) => v.key).toSet();
      final problems = <String>[];
      data.forEach((k, t) {
        if (!keys.contains(k)) problems.add('مفتاح غريب: $k');
        if (t is! String) {
          problems.add('$k: ليس نصاً');
          return;
        }
        if (t.contains('\uFFFD')) problems.add('$k: U+FFFD');
        if (_htmlTag.hasMatch(t)) problems.add('$k: وسوم HTML');
        if (t.trim().isNotEmpty && !_baseLetter.hasMatch(t)) problems.add('$k: بلا حروف عربية');
      });
      expect(problems, isEmpty, reason: _fmt(problems));
    });
  });

  group('فهارس VerseData (الأداء والصحة)', () {
    test('byKey وindexOfKey متسقان لكل آية', () {
      final problems = <String>[];
      final list = VerseData.verses;
      expect(list.length, kExpectedTotal);
      expect(VerseData.count, kExpectedTotal);
      for (var i = 0; i < list.length; i++) {
        final v = list[i];
        if (!identical(VerseData.byKey(v.key), v)) problems.add('byKey(${v.key})');
        if (VerseData.indexOfKey(v.key) != i) problems.add('indexOfKey(${v.key})');
      }
      expect(VerseData.byKey('999:999'), isNull);
      expect(VerseData.indexOfKey('999:999'), -1);
      expect(problems, isEmpty, reason: _fmt(problems));
    });

    test('byPage يغطي 604 صفحة ومجموع آياتها 6236 بالترتيب', () {
      var total = 0;
      final problems = <String>[];
      for (var p = 1; p <= kExpectedPages; p++) {
        final vs = VerseData.byPage(p);
        if (vs.isEmpty) problems.add('الصفحة $p فارغة');
        for (final v in vs) {
          if (v.page != p) problems.add('${v.key} في صفحة خاطئة');
        }
        total += vs.length;
      }
      expect(VerseData.byPage(0), isEmpty);
      expect(VerseData.byPage(605), isEmpty);
      expect(total, kExpectedTotal);
      expect(problems, isEmpty, reason: _fmt(problems));
    });

    test('فهرس البحث يجد آية رغم علامات الوقف والتشكيل', () {
      final hits = VerseData.searchIndex
          .where((iv) => iv.normText.contains(normalizeArabic('لا ريب فيه')))
          .map((iv) => iv.verse.key)
          .toList();
      expect(hits, contains('2:2'));
      expect(VerseData.searchIndex.length, kExpectedTotal);
    });
  });
}
