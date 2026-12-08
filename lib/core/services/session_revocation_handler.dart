import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';

import 'admin_session_manager.dart';
import 'customer_session_manager.dart';
import 'notification_service.dart';
import 'partner_session_manager.dart';
import 'staff_session_manager.dart';
import '../../features/admin/login/admin_login_screen.dart';
import '../../features/welcome/welcome_screen.dart';

class SessionRevocationHandler {
  static final GlobalKey<NavigatorState> navigatorKey =
      GlobalKey<NavigatorState>();
  static final GlobalKey<ScaffoldMessengerState> messengerKey =
      GlobalKey<ScaffoldMessengerState>();

  static bool _isHandlingRevocation = false;
  static bool _revocationHandledForCurrentSession = false;

  @visibleForTesting
  static bool? isWebOverride;

  @visibleForTesting
  static bool get isHandlingRevocation => _isHandlingRevocation;

  @visibleForTesting
  static bool get hasHandledRevocationForCurrentSession =>
      _revocationHandledForCurrentSession;

  /// Marks a new authenticated session as established so a future independent
  /// revocation will be handled normally.
  static void markSessionEstablished() {
    _revocationHandledForCurrentSession = false;
  }

  static const String sessionRevokedMessage =
      'Your account was logged in on another device. Please log in again.';

  static bool isSessionRevokedError(String? message) {
    if (message == null) return false;
    final lower = message.toLowerCase();
    return lower.contains('another device') ||
        lower.contains('session expired') ||
        lower.contains('session revoked');
  }

  static Future<void> _safeClear(Future<void> Function() clearFn) async {
    try {
      await clearFn();
    } catch (_) {
      // Continue clearing remaining sessions and redirecting to login
    }
  }

  static Future<void> handleSessionRevocation({String? role}) async {
    if (_isHandlingRevocation || _revocationHandledForCurrentSession) return;
    _isHandlingRevocation = true;
    _revocationHandledForCurrentSession = true;

    try {
      // 1. Clear credentials and cached user info across all sessions
      await _safeClear(() => AdminSessionManager.instance.clearSession());
      await _safeClear(() => StaffSessionManager.instance.clearSession());
      await _safeClear(() => PartnerSessionManager.instance.clearSession());
      await _safeClear(() => CustomerSessionManager.instance.clearSession());
      try {
        NotificationService.instance.stopPolling();
      } catch (_) {}

      // 2. Resolve Navigator
      final nav = navigatorKey.currentState;

      if (nav != null) {
        final isWeb = isWebOverride ?? kIsWeb;
        final Widget targetLogin =
            isWeb ? const AdminLoginScreen() : const WelcomeScreen();

        nav.pushAndRemoveUntil(
          MaterialPageRoute(builder: (_) => targetLogin),
          (route) => false,
        );

        // Show message via messengerKey without BuildContext
        messengerKey.currentState?.showSnackBar(
          const SnackBar(
            content: Text(sessionRevokedMessage),
            backgroundColor: Color(0xFFC62828),
            duration: Duration(seconds: 4),
          ),
        );
      }
    } finally {
      _isHandlingRevocation = false;
    }
  }
}
