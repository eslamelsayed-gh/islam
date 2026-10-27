import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'app.dart';
import 'data/preferences.dart';
import 'data/sample_data.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  await PreferencesService.init();
  await TafsirData.load();
  runApp(const ProviderScope(child: IslamApp()));
  // بناء فهرس البحث بعد استقرار الواجهة حتى لا يتأخر أول إطار
  Future<void>.delayed(const Duration(seconds: 2), VerseData.warmUp);
}
