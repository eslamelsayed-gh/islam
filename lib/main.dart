import 'dart:async';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'app.dart';
import 'data/preferences.dart';

/// يعرض الخطأ على الشاشة بدل التجمّد، لتسهيل معرفة السبب
class _ErrorApp extends StatelessWidget {
  final String message;
  const _ErrorApp(this.message);

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      debugShowCheckedModeBanner: false,
      home: Scaffold(
        backgroundColor: Colors.black,
        body: SafeArea(
          child: SingleChildScrollView(
            padding: const EdgeInsets.all(16),
            child: Directionality(
              textDirection: TextDirection.ltr,
              child: Text(
                'Startup error:\n\n$message',
                style: const TextStyle(color: Colors.redAccent, fontSize: 13),
              ),
            ),
          ),
        ),
      ),
    );
  }
}

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();

  // أي خطأ في بناء الواجهة يظهر نصاً بدل المربع الرمادي
  ErrorWidget.builder = (details) => Material(
        color: Colors.black,
        child: SingleChildScrollView(
          padding: const EdgeInsets.all(16),
          child: Directionality(
            textDirection: TextDirection.ltr,
            child: Text(
              'UI error:\n\n${details.exceptionAsString()}\n\n${details.stack}',
              style: const TextStyle(color: Colors.redAccent, fontSize: 12),
            ),
          ),
        ),
      );

  await runZonedGuarded<Future<void>>(() async {
    try {
      await PreferencesService.init().timeout(const Duration(seconds: 10));
    } catch (e, s) {
      runApp(_ErrorApp('$e\n\n$s'));
      return;
    }
    runApp(const ProviderScope(child: IslamApp()));
  }, (error, stack) {
    debugPrint('Uncaught: $error\n$stack');
  });
}
