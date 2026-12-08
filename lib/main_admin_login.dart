import 'package:flutter/material.dart';

import 'core/services/notification_service.dart';
import 'core/services/session_revocation_handler.dart';
import 'features/admin/login/admin_login_screen.dart';

void main() {
  WidgetsFlutterBinding.ensureInitialized();

  NotificationService.instance.attachBinding();

  runApp(
    MaterialApp(
      debugShowCheckedModeBanner: false,
      title: 'ScoreOne',
      navigatorKey: SessionRevocationHandler.navigatorKey,
      scaffoldMessengerKey: SessionRevocationHandler.messengerKey,
      theme: ThemeData(
        useMaterial3: true,
        fontFamily: 'Arial',
      ),
      home: const AdminLoginScreen(),
    ),
  );
}
