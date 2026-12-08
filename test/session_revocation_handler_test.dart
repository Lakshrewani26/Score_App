import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:score_app/core/services/admin_session_manager.dart';
import 'package:score_app/core/services/customer_session_manager.dart';
import 'package:score_app/core/services/notification_service.dart';
import 'package:score_app/core/services/partner_session_manager.dart';
import 'package:score_app/core/services/session_revocation_handler.dart';
import 'package:score_app/core/services/staff_session_manager.dart';
import 'package:score_app/features/admin/login/admin_login_screen.dart';
import 'package:score_app/features/welcome/welcome_screen.dart';

class _ThrowingAdminSessionManager extends AdminSessionManager {
  @override
  Future<void> clearSession() async {
    throw StateError('Simulated storage failure');
  }
}

class _DelayedAdminSessionManager extends AdminSessionManager {
  final Completer<void> completer = Completer<void>();

  @override
  Future<void> clearSession() => completer.future;
}

class _PushCountingObserver extends NavigatorObserver {
  int pushCount = 0;

  @override
  void didPush(Route<dynamic> route, Route<dynamic>? previousRoute) {
    pushCount++;
    super.didPush(route, previousRoute);
  }
}

void main() {
  late AdminSessionManager originalAdminManager;

  setUp(() {
    originalAdminManager = AdminSessionManager.instance;
    SessionRevocationHandler.isWebOverride = null;
    SessionRevocationHandler.markSessionEstablished();
    NotificationService.instance.resetStateForTesting();
  });

  tearDown(() async {
    AdminSessionManager.instance = originalAdminManager;
    SessionRevocationHandler.isWebOverride = null;
    SessionRevocationHandler.markSessionEstablished();
    NotificationService.instance.resetStateForTesting();
    await AdminSessionManager.instance.clearSession();
    await StaffSessionManager.instance.clearSession();
    await PartnerSessionManager.instance.clearSession();
    await CustomerSessionManager.instance.clearSession();
  });

  group('SessionRevocationHandler.isSessionRevokedError', () {
    test('returns true for exact backend error message', () {
      expect(
        SessionRevocationHandler.isSessionRevokedError(
          'Your account was logged in on another device. Please log in again.',
        ),
        isTrue,
      );
    });

    test('returns true for message containing "another device"', () {
      expect(
        SessionRevocationHandler.isSessionRevokedError(
          'Session invalid: another device is active.',
        ),
        isTrue,
      );
    });

    test('returns true for message containing "session expired"', () {
      expect(
        SessionRevocationHandler.isSessionRevokedError('session expired'),
        isTrue,
      );
    });

    test('returns true for message containing "session revoked"', () {
      expect(
        SessionRevocationHandler.isSessionRevokedError('session revoked'),
        isTrue,
      );
    });

    test('returns false for ordinary 401 message', () {
      expect(
        SessionRevocationHandler.isSessionRevokedError('Not authenticated'),
        isFalse,
      );
    });

    test('returns false for null message', () {
      expect(SessionRevocationHandler.isSessionRevokedError(null), isFalse);
    });

    test('returns false for empty string', () {
      expect(SessionRevocationHandler.isSessionRevokedError(''), isFalse);
    });

    test('is case-insensitive — uppercase ANOTHER DEVICE matches', () {
      expect(
        SessionRevocationHandler.isSessionRevokedError('ANOTHER DEVICE'),
        isTrue,
      );
    });
  });

  group('SessionRevocationHandler.sessionRevokedMessage', () {
    test('constant matches the expected UI message', () {
      expect(
        SessionRevocationHandler.sessionRevokedMessage,
        equals(
          'Your account was logged in on another device. Please log in again.',
        ),
      );
    });
  });

  group('SessionRevocationHandler.handleSessionRevocation', () {
    for (final role in ['admin', 'staff', 'partner', 'customer', null]) {
      testWidgets(
        'mobile revocation for role "$role" redirects to WelcomeScreen with revoked message',
        (tester) async {
          SessionRevocationHandler.isWebOverride = false;

          await tester.pumpWidget(
            MaterialApp(
              navigatorKey: SessionRevocationHandler.navigatorKey,
              scaffoldMessengerKey: SessionRevocationHandler.messengerKey,
              home: const Scaffold(body: Text('Active Session')),
            ),
          );

          await SessionRevocationHandler.handleSessionRevocation(role: role);
          await tester.pumpAndSettle();

          expect(find.byType(WelcomeScreen), findsOneWidget);
          expect(
            find.text(SessionRevocationHandler.sessionRevokedMessage),
            findsOneWidget,
          );
          expect(SessionRevocationHandler.isHandlingRevocation, isFalse);
        },
      );
    }

    testWidgets(
      'Admin Web revocation redirects to AdminLoginScreen and preserves keys',
      (tester) async {
        SessionRevocationHandler.isWebOverride = true;

        await tester.pumpWidget(
          MaterialApp(
            navigatorKey: SessionRevocationHandler.navigatorKey,
            scaffoldMessengerKey: SessionRevocationHandler.messengerKey,
            home: const Scaffold(body: Text('Admin Dashboard')),
          ),
        );

        await SessionRevocationHandler.handleSessionRevocation(role: 'admin');
        await tester.pumpAndSettle();

        expect(find.byType(AdminLoginScreen), findsOneWidget);
        expect(
          find.text(SessionRevocationHandler.sessionRevokedMessage),
          findsOneWidget,
        );
        expect(SessionRevocationHandler.isHandlingRevocation, isFalse);
      },
    );

    testWidgets(
      'attempts remaining session managers and still navigates if one clearSession throws',
      (tester) async {
        SessionRevocationHandler.isWebOverride = false;
        AdminSessionManager.instance = _ThrowingAdminSessionManager();

        await StaffSessionManager.instance.saveSession(
          token: 'staff_tok',
          user: const StaffUser(
            id: 2,
            name: 'Staff',
            mobile: '8888888888',
            role: 'staff',
            isActive: true,
            staffId: 'STF-02',
          ),
        );
        await PartnerSessionManager.instance.saveSession(
          token: 'partner_tok',
          user: const PartnerUser(
            id: 3,
            name: 'Partner',
            mobile: '7777777777',
            role: 'partner',
          ),
        );
        await CustomerSessionManager.instance.saveSession(
          token: 'customer_tok',
          user: const CustomerUser(
            id: 4,
            name: 'Customer',
            mobile: '6666666666',
            role: 'customer',
          ),
        );

        await tester.pumpWidget(
          MaterialApp(
            navigatorKey: SessionRevocationHandler.navigatorKey,
            scaffoldMessengerKey: SessionRevocationHandler.messengerKey,
            home: const Scaffold(body: Text('Active Screen')),
          ),
        );

        await expectLater(
          SessionRevocationHandler.handleSessionRevocation(role: 'admin'),
          completes,
        );
        await tester.pumpAndSettle();

        // Remaining session managers must be cleared and polling stopped
        expect(StaffSessionManager.instance.isAuthenticated, isFalse);
        expect(PartnerSessionManager.instance.isAuthenticated, isFalse);
        expect(CustomerSessionManager.instance.isAuthenticated, isFalse);
        expect(NotificationService.instance.isPolling, isFalse);

        // Navigation to WelcomeScreen must still occur
        expect(find.byType(WelcomeScreen), findsOneWidget);
        expect(SessionRevocationHandler.isHandlingRevocation, isFalse);
      },
    );

    testWidgets(
      'deduplicates simultaneous revocation calls and resets guard without timer leaks',
      (tester) async {
        SessionRevocationHandler.isWebOverride = false;
        final delayedAdmin = _DelayedAdminSessionManager();
        AdminSessionManager.instance = delayedAdmin;
        final observer = _PushCountingObserver();

        await tester.pumpWidget(
          MaterialApp(
            navigatorKey: SessionRevocationHandler.navigatorKey,
            scaffoldMessengerKey: SessionRevocationHandler.messengerKey,
            navigatorObservers: [observer],
            home: const Scaffold(body: Text('Active Screen')),
          ),
        );
        final initialPushes = observer.pushCount;

        // Fire three simultaneous revocation requests while first clear is in-flight
        final f1 = SessionRevocationHandler.handleSessionRevocation(
          role: 'admin',
        );
        final f2 = SessionRevocationHandler.handleSessionRevocation(
          role: 'staff',
        );
        final f3 = SessionRevocationHandler.handleSessionRevocation(
          role: 'partner',
        );

        expect(SessionRevocationHandler.isHandlingRevocation, isTrue);

        // Complete the first clearSession
        delayedAdmin.completer.complete();
        await Future.wait([f1, f2, f3]);
        await tester.pumpAndSettle();

        // Only one navigation push should have occurred
        expect(observer.pushCount - initialPushes, equals(1));
        expect(find.byType(WelcomeScreen), findsOneWidget);
        // Guard resets cleanly with no pending timers
        expect(SessionRevocationHandler.isHandlingRevocation, isFalse);
      },
    );

    testWidgets(
      'ignores multiple sequential delayed 401 responses for the same revoked session',
      (tester) async {
        SessionRevocationHandler.isWebOverride = false;
        final observer = _PushCountingObserver();

        await StaffSessionManager.instance.saveSession(
          token: 'staff_tok',
          user: const StaffUser(
            id: 2,
            name: 'Staff',
            mobile: '8888888888',
            role: 'staff',
            isActive: true,
            staffId: 'STF-02',
          ),
        );

        await tester.pumpWidget(
          MaterialApp(
            navigatorKey: SessionRevocationHandler.navigatorKey,
            scaffoldMessengerKey: SessionRevocationHandler.messengerKey,
            navigatorObservers: [observer],
            home: const Scaffold(body: Text('Active Screen')),
          ),
        );
        final initialPushes = observer.pushCount;

        // First 401 revocation completes fully (including finally block)
        await SessionRevocationHandler.handleSessionRevocation(role: 'staff');
        await tester.pumpAndSettle();

        expect(observer.pushCount - initialPushes, equals(1));
        expect(SessionRevocationHandler.isHandlingRevocation, isFalse);
        expect(
          SessionRevocationHandler.hasHandledRevocationForCurrentSession,
          isTrue,
        );

        // Sequential delayed 401 responses arrive after first cleanup completed
        await SessionRevocationHandler.handleSessionRevocation(role: 'staff');
        await SessionRevocationHandler.handleSessionRevocation(role: 'admin');
        await tester.pumpAndSettle();

        // No additional navigation pushes should occur
        expect(observer.pushCount - initialPushes, equals(1));
        expect(find.byType(WelcomeScreen), findsOneWidget);
      },
    );

    testWidgets(
      'establishing a new session resets protection so a genuine later revocation is handled',
      (tester) async {
        SessionRevocationHandler.isWebOverride = false;
        final observer = _PushCountingObserver();

        await StaffSessionManager.instance.saveSession(
          token: 'staff_tok_1',
          user: const StaffUser(
            id: 2,
            name: 'Staff',
            mobile: '8888888888',
            role: 'staff',
            isActive: true,
            staffId: 'STF-02',
          ),
        );

        await tester.pumpWidget(
          MaterialApp(
            navigatorKey: SessionRevocationHandler.navigatorKey,
            scaffoldMessengerKey: SessionRevocationHandler.messengerKey,
            navigatorObservers: [observer],
            home: const Scaffold(body: Text('Active Screen')),
          ),
        );
        final initialPushes = observer.pushCount;

        // First session is revoked
        await SessionRevocationHandler.handleSessionRevocation(role: 'staff');
        await tester.pumpAndSettle();
        expect(observer.pushCount - initialPushes, equals(1));
        expect(
          SessionRevocationHandler.hasHandledRevocationForCurrentSession,
          isTrue,
        );

        // User logs in again, establishing a new session
        await StaffSessionManager.instance.saveSession(
          token: 'staff_tok_2',
          user: const StaffUser(
            id: 2,
            name: 'Staff',
            mobile: '8888888888',
            role: 'staff',
            isActive: true,
            staffId: 'STF-02',
          ),
        );
        expect(
          SessionRevocationHandler.hasHandledRevocationForCurrentSession,
          isFalse,
        );

        // New session is genuinely revoked later
        await SessionRevocationHandler.handleSessionRevocation(role: 'staff');
        await tester.pumpAndSettle();

        expect(observer.pushCount - initialPushes, equals(2));
        expect(find.byType(WelcomeScreen), findsOneWidget);
      },
    );
  });
}
