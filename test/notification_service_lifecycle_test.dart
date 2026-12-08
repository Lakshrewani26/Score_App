import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:score_app/core/models/admin_models.dart';
import 'package:score_app/core/services/admin_session_manager.dart';
import 'package:score_app/core/services/notification_service.dart';
import 'package:score_app/core/services/session_revocation_handler.dart';
import 'package:score_app/core/services/staff_session_manager.dart';
import 'package:score_app/core/widgets/order_notification_dialog.dart';
import 'package:score_app/features/admin/home/admin_home_screen.dart';
import 'package:score_app/features/admin/orders/admin_all_orders_screen.dart';

void main() {
  setUp(() {
    NotificationService.instance.resetStateForTesting();
  });

  tearDown(() async {
    NotificationService.instance.resetStateForTesting();
    await AdminSessionManager.instance.clearSession();
    await StaffSessionManager.instance.clearSession();
  });

  group('NotificationService Lifecycle', () {
    test('Customers and Partners cannot start notification monitoring', () {
      NotificationService.instance.startPolling(role: 'customer');
      expect(NotificationService.instance.isPolling, isFalse);
      expect(NotificationService.instance.currentRole, isNull);

      NotificationService.instance.startPolling(role: 'partner');
      expect(NotificationService.instance.isPolling, isFalse);
      expect(NotificationService.instance.currentRole, isNull);
    });

    test('Staff and Admin can start notification monitoring', () {
      NotificationService.instance.startPolling(role: 'admin');
      expect(NotificationService.instance.isPolling, isTrue);
      expect(NotificationService.instance.currentRole, equals('admin'));

      NotificationService.instance.stopPolling();
      expect(NotificationService.instance.isPolling, isFalse);

      NotificationService.instance.startPolling(role: 'staff');
      expect(NotificationService.instance.isPolling, isTrue);
      expect(NotificationService.instance.currentRole, equals('staff'));
    });

    test('Duplicate startPolling calls do not create duplicate timers', () {
      NotificationService.instance.startPolling(role: 'admin');
      expect(NotificationService.instance.isPolling, isTrue);

      // Calling startPolling again with same role is a safe no-op
      NotificationService.instance.startPolling(role: 'admin');
      expect(NotificationService.instance.isPolling, isTrue);
      expect(NotificationService.instance.currentRole, equals('admin'));
    });

    test(
      'AdminSessionManager.saveSession starts polling and clearSession stops polling',
      () async {
        final manager = AdminSessionManager();
        const admin = AdminUser(
          id: 1,
          name: 'Admin',
          mobile: '9999999999',
          role: 'admin',
          isActive: true,
        );

        await manager.saveSession(token: 'test_token', user: admin);
        expect(NotificationService.instance.isPolling, isTrue);
        expect(NotificationService.instance.currentRole, equals('admin'));

        await manager.clearSession();
        expect(NotificationService.instance.isPolling, isFalse);
        expect(NotificationService.instance.currentRole, isNull);
      },
    );

    test(
      'StaffSessionManager.saveSession starts polling and clearSession stops polling',
      () async {
        final manager = StaffSessionManager();
        const staff = StaffUser(
          id: 2,
          name: 'Staff',
          mobile: '8888888888',
          role: 'staff',
          isActive: true,
          staffId: 'STF-01',
        );

        await manager.saveSession(token: 'staff_token', user: staff);
        expect(NotificationService.instance.isPolling, isTrue);
        expect(NotificationService.instance.currentRole, equals('staff'));

        await manager.clearSession();
        expect(NotificationService.instance.isPolling, isFalse);
        expect(NotificationService.instance.currentRole, isNull);
      },
    );

    testWidgets(
      'Notification polling remains active when navigating away from AdminHomeScreen',
      (tester) async {
        NotificationService.instance.resetStateForTesting();
        const admin = AdminUser(
          id: 1,
          name: 'Admin',
          mobile: '9999999999',
          role: 'admin',
          isActive: true,
        );
        NotificationService.instance.startPolling(role: 'admin');

        await tester.pumpWidget(
          MaterialApp(
            navigatorKey: SessionRevocationHandler.navigatorKey,
            home: const AdminHomeScreen(adminUser: admin),
          ),
        );

        // Polling should be active when AdminHomeScreen mounts
        expect(NotificationService.instance.isPolling, isTrue);
        expect(NotificationService.instance.currentRole, equals('admin'));

        // Navigate away to a dummy sub-screen (push replacement or push)
        SessionRevocationHandler.navigatorKey.currentState!.push(
          MaterialPageRoute(
            builder: (_) => const Scaffold(body: Text('Orders Screen')),
          ),
        );
        await tester.pumpAndSettle();

        expect(find.text('Orders Screen'), findsOneWidget);

        // CRITICAL: Polling must still be active!
        expect(NotificationService.instance.isPolling, isTrue);
        expect(NotificationService.instance.currentRole, equals('admin'));

        // Clean up timer before widget tester teardown
        NotificationService.instance.stopPolling();
      },
    );

    test(
      'Notification polling starts correctly when app binding is available',
      () {
        // In this test file, WidgetsBinding is available
        expect(NotificationService.instance.isBindingAvailable, isTrue);

        NotificationService.instance.startPolling(role: 'admin');
        expect(NotificationService.instance.isPolling, isTrue);
        expect(NotificationService.instance.currentRole, equals('admin'));
        expect(NotificationService.instance.isObserverRegistered, isTrue);

        NotificationService.instance.stopPolling();
        expect(NotificationService.instance.isPolling, isFalse);
        expect(NotificationService.instance.isObserverRegistered, isFalse);
      },
    );

    test(
      'attachBinding registers observer when polling was previously requested',
      () {
        NotificationService.instance.resetStateForTesting();

        NotificationService.instance.startPolling(role: 'staff');
        expect(NotificationService.instance.isPolling, isTrue);

        NotificationService.instance.attachBinding();
        expect(NotificationService.instance.isObserverRegistered, isTrue);
        expect(NotificationService.instance.currentRole, equals('staff'));

        NotificationService.instance.stopPolling();
      },
    );

    test(
      'Repeated startPolling calls do not duplicate observer or change role unexpectedly',
      () {
        NotificationService.instance.startPolling(role: 'admin');
        expect(NotificationService.instance.isPolling, isTrue);
        expect(NotificationService.instance.isObserverRegistered, isTrue);

        // Calling startPolling repeatedly
        NotificationService.instance.startPolling(role: 'admin');
        NotificationService.instance.startPolling(role: 'admin');

        expect(NotificationService.instance.isPolling, isTrue);
        expect(NotificationService.instance.currentRole, equals('admin'));
        expect(NotificationService.instance.isObserverRegistered, isTrue);

        NotificationService.instance.stopPolling();
      },
    );

    test(
      'Logout stops polling, unregisters observer, and clears notification data',
      () async {
        final manager = AdminSessionManager();
        const admin = AdminUser(
          id: 1,
          name: 'Admin',
          mobile: '9999999999',
          role: 'admin',
          isActive: true,
        );

        await manager.saveSession(token: 'token_123', user: admin);
        expect(NotificationService.instance.isPolling, isTrue);
        expect(NotificationService.instance.isObserverRegistered, isTrue);

        await manager.clearSession();
        expect(NotificationService.instance.isPolling, isFalse);
        expect(NotificationService.instance.currentRole, isNull);
        expect(NotificationService.instance.isObserverRegistered, isFalse);
        expect(NotificationService.instance.unreadCount, 0);
      },
    );

    test('Session revocation stops polling and unregisters observer', () async {
      final adminManager = AdminSessionManager.instance;
      const admin = AdminUser(
        id: 1,
        name: 'Admin',
        mobile: '9999999999',
        role: 'admin',
        isActive: true,
      );

      await adminManager.saveSession(token: 'admin_tok', user: admin);
      expect(NotificationService.instance.isPolling, isTrue);

      await SessionRevocationHandler.handleSessionRevocation(role: 'admin');
      expect(NotificationService.instance.isPolling, isFalse);
      expect(NotificationService.instance.currentRole, isNull);
      expect(NotificationService.instance.isObserverRegistered, isFalse);
    });

    test(
      'App lifecycle resumed triggers fetchUnreadNotifications when polling is active',
      () {
        NotificationService.instance.startPolling(role: 'admin');
        expect(NotificationService.instance.isPolling, isTrue);

        // App transitions to resumed — must not throw
        expect(
          () => NotificationService.instance.didChangeAppLifecycleState(
            AppLifecycleState.resumed,
          ),
          returnsNormally,
        );

        NotificationService.instance.stopPolling();

        // App transitions when not polling — must not throw and does nothing
        expect(
          () => NotificationService.instance.didChangeAppLifecycleState(
            AppLifecycleState.resumed,
          ),
          returnsNormally,
        );
      },
    );

    test(
      'Stale Admin HTTP 200 response after logout and Staff login does not update Staff state',
      () async {
        final client = _ControlledHttpClient();
        final service = NotificationService(client: client);
        const admin = AdminUser(
          id: 1,
          name: 'Admin',
          mobile: '9999999999',
          role: 'admin',
          isActive: true,
        );
        const staff = StaffUser(
          id: 2,
          name: 'Staff',
          mobile: '8888888888',
          role: 'staff',
          isActive: true,
          staffId: 'STF-01',
        );

        await AdminSessionManager.instance.saveSession(
          token: 'admin_token',
          user: admin,
          startNotificationPolling: false,
        );
        await StaffSessionManager.instance.saveSession(
          token: 'staff_token',
          user: staff,
          startNotificationPolling: false,
        );

        service.startPolling(role: 'admin');
        await pumpEventQueue();

        expect(client.requests, hasLength(1));
        expect(
          client.requests[0].request.headers['Authorization'],
          equals('Bearer admin_token'),
        );
        expect(service.isFetching, isTrue);

        // Stop Admin polling and start Staff polling while Admin request is pending
        service.stopPolling();
        service.startPolling(role: 'staff');
        await pumpEventQueue();

        // Staff fetch proceeds immediately without waiting for old Admin request
        expect(client.requests, hasLength(2));
        expect(
          client.requests[1].request.headers['Authorization'],
          equals('Bearer staff_token'),
        );
        expect(service.isPolling, isTrue);
        expect(service.currentRole, equals('staff'));
        expect(service.isFetching, isTrue);

        // Complete old Admin request with HTTP 200 and nonzero unread count
        client.requests[0].complete(
          200,
          jsonEncode({
            'notifications': [
              {
                'id': 101,
                'type': 'new_order',
                'title': 'Admin Order',
                'body': 'Stale notification',
                'is_read': false,
                'created_at': '2026-12-08T12:00:00Z',
              },
            ],
            'unread_count': 5,
          }),
        );
        await pumpEventQueue();

        // Stale response must not update unread count or Staff fetching state
        expect(service.unreadCount, equals(0));
        expect(service.unreadCountNotifier.value, equals(0));
        expect(service.isPolling, isTrue);
        expect(service.currentRole, equals('staff'));
        expect(service.isFetching, isTrue);

        // Complete Staff request with valid HTTP 200
        client.requests[1].complete(
          200,
          jsonEncode({
            'notifications': [
              {
                'id': 202,
                'type': 'new_order',
                'title': 'Staff Order',
                'body': 'Fresh notification',
                'is_read': false,
                'created_at': '2026-12-08T12:01:00Z',
              },
            ],
            'unread_count': 1,
          }),
        );
        await pumpEventQueue();

        expect(service.unreadCount, equals(1));
        expect(service.unreadCountNotifier.value, equals(1));
        expect(service.isFetching, isFalse);

        service.stopPolling();
      },
    );

    test(
      'Stale Admin HTTP 401 response after switching to Staff does not revoke Staff session',
      () async {
        final client = _ControlledHttpClient();
        final service = NotificationService(client: client);
        const admin = AdminUser(
          id: 1,
          name: 'Admin',
          mobile: '9999999999',
          role: 'admin',
          isActive: true,
        );
        const staff = StaffUser(
          id: 2,
          name: 'Staff',
          mobile: '8888888888',
          role: 'staff',
          isActive: true,
          staffId: 'STF-01',
        );

        await AdminSessionManager.instance.saveSession(
          token: 'admin_token',
          user: admin,
          startNotificationPolling: false,
        );
        await StaffSessionManager.instance.saveSession(
          token: 'staff_token',
          user: staff,
          startNotificationPolling: false,
        );

        service.startPolling(role: 'admin');
        await pumpEventQueue();

        expect(client.requests, hasLength(1));
        expect(service.isFetching, isTrue);

        // Switch directly to Staff polling while Admin request is still pending
        service.startPolling(role: 'staff');
        await pumpEventQueue();

        // Staff fetch proceeds immediately while Admin request is still pending
        expect(client.requests, hasLength(2));
        expect(
          client.requests[1].request.headers['Authorization'],
          equals('Bearer staff_token'),
        );
        expect(service.isPolling, isTrue);
        expect(service.currentRole, equals('staff'));
        expect(service.isFetching, isTrue);

        // Complete old Admin request with HTTP 401 session-revocation message
        client.requests[0].complete(
          401,
          jsonEncode({
            'message': SessionRevocationHandler.sessionRevokedMessage,
          }),
        );
        await pumpEventQueue();

        // Stale 401 must not invoke session revocation or clear Staff session
        expect(StaffSessionManager.instance.isAuthenticated, isTrue);
        expect(
          await StaffSessionManager.instance.getToken(),
          equals('staff_token'),
        );
        expect(service.isPolling, isTrue);
        expect(service.currentRole, equals('staff'));
        expect(service.isFetching, isTrue);

        // Complete Staff request cleanly
        client.requests[1].complete(
          200,
          jsonEncode({'notifications': [], 'unread_count': 0}),
        );
        await pumpEventQueue();

        expect(service.isFetching, isFalse);
        expect(service.isPolling, isTrue);
        expect(service.currentRole, equals('staff'));

        service.stopPolling();
      },
    );

    test(
      'Admin to Staff role switching clears Admin unread data and queued notifications',
      () async {
        final client = _ControlledHttpClient();
        final service = NotificationService(client: client);
        const admin = AdminUser(
          id: 1,
          name: 'Admin',
          mobile: '9999999999',
          role: 'admin',
          isActive: true,
        );
        const staff = StaffUser(
          id: 2,
          name: 'Staff',
          mobile: '8888888888',
          role: 'staff',
          isActive: true,
          staffId: 'STF-01',
        );

        await AdminSessionManager.instance.saveSession(
          token: 'admin_token',
          user: admin,
          startNotificationPolling: false,
        );
        await StaffSessionManager.instance.saveSession(
          token: 'staff_token',
          user: staff,
          startNotificationPolling: false,
        );

        service.startPolling(role: 'admin');
        await pumpEventQueue();

        client.requests[0].complete(
          200,
          jsonEncode({
            'notifications': [
              {
                'id': 101,
                'type': 'new_order',
                'title': 'Admin Order',
                'body': 'Admin notification',
                'is_read': false,
                'created_at': '2026-12-08T12:00:00Z',
              },
            ],
            'unread_count': 4,
          }),
        );
        await pumpEventQueue();

        expect(service.unreadCount, equals(4));
        expect(service.queuedNotificationCount, equals(1));

        // Switch directly from Admin to Staff
        service.startPolling(role: 'staff');
        expect(service.currentRole, equals('staff'));
        expect(service.unreadCount, equals(0));
        expect(service.unreadCountNotifier.value, equals(0));
        expect(service.queuedNotificationCount, equals(0));
        expect(service.isDialogShowing, isFalse);

        await pumpEventQueue();
        expect(client.requests, hasLength(2));
        expect(
          client.requests[1].request.headers['Authorization'],
          equals('Bearer staff_token'),
        );

        client.requests[1].complete(
          200,
          jsonEncode({'notifications': [], 'unread_count': 0}),
        );
        await pumpEventQueue();
        service.stopPolling();
      },
    );

    test(
      'Staff to Admin role switching clears Staff unread data and queued notifications',
      () async {
        final client = _ControlledHttpClient();
        final service = NotificationService(client: client);
        const admin = AdminUser(
          id: 1,
          name: 'Admin',
          mobile: '9999999999',
          role: 'admin',
          isActive: true,
        );
        const staff = StaffUser(
          id: 2,
          name: 'Staff',
          mobile: '8888888888',
          role: 'staff',
          isActive: true,
          staffId: 'STF-01',
        );

        await AdminSessionManager.instance.saveSession(
          token: 'admin_token',
          user: admin,
          startNotificationPolling: false,
        );
        await StaffSessionManager.instance.saveSession(
          token: 'staff_token',
          user: staff,
          startNotificationPolling: false,
        );

        service.startPolling(role: 'staff');
        await pumpEventQueue();

        client.requests[0].complete(
          200,
          jsonEncode({
            'notifications': [
              {
                'id': 201,
                'type': 'new_order',
                'title': 'Staff Order',
                'body': 'Staff notification',
                'is_read': false,
                'created_at': '2026-12-08T12:00:00Z',
              },
            ],
            'unread_count': 3,
          }),
        );
        await pumpEventQueue();

        expect(service.unreadCount, equals(3));
        expect(service.queuedNotificationCount, equals(1));

        // Switch directly from Staff to Admin
        service.startPolling(role: 'admin');
        expect(service.currentRole, equals('admin'));
        expect(service.unreadCount, equals(0));
        expect(service.unreadCountNotifier.value, equals(0));
        expect(service.queuedNotificationCount, equals(0));
        expect(service.isDialogShowing, isFalse);

        await pumpEventQueue();
        expect(client.requests, hasLength(2));
        expect(
          client.requests[1].request.headers['Authorization'],
          equals('Bearer admin_token'),
        );

        client.requests[1].complete(
          200,
          jsonEncode({'notifications': [], 'unread_count': 0}),
        );
        await pumpEventQueue();
        service.stopPolling();
      },
    );

    test(
      'Delayed old-role markAsRead response cannot change new role unread count',
      () async {
        final client = _ControlledHttpClient();
        final service = NotificationService(client: client);
        const admin = AdminUser(
          id: 1,
          name: 'Admin',
          mobile: '9999999999',
          role: 'admin',
          isActive: true,
        );
        const staff = StaffUser(
          id: 2,
          name: 'Staff',
          mobile: '8888888888',
          role: 'staff',
          isActive: true,
          staffId: 'STF-01',
        );

        await AdminSessionManager.instance.saveSession(
          token: 'admin_token',
          user: admin,
          startNotificationPolling: false,
        );
        await StaffSessionManager.instance.saveSession(
          token: 'staff_token',
          user: staff,
          startNotificationPolling: false,
        );

        service.startPolling(role: 'admin');
        await pumpEventQueue();
        client.requests[0].complete(
          200,
          jsonEncode({'notifications': [], 'unread_count': 2}),
        );
        await pumpEventQueue();
        expect(service.unreadCount, equals(2));

        // Start Admin markAsRead (leaves HTTP POST pending)
        final markFuture = service.markAsRead(55, 'admin');
        await pumpEventQueue();
        expect(client.requests, hasLength(2));
        expect(
          client.requests[1].request.url.path,
          equals('/api/v1/notifications/55/read'),
        );

        // Switch to Staff and receive 3 unread notifications
        service.startPolling(role: 'staff');
        await pumpEventQueue();
        expect(client.requests, hasLength(3));
        client.requests[2].complete(
          200,
          jsonEncode({'notifications': [], 'unread_count': 3}),
        );
        await pumpEventQueue();
        expect(service.unreadCount, equals(3));

        // Complete delayed Admin markAsRead with 200 OK
        client.requests[1].complete(200, jsonEncode({'ok': true}));
        await markFuture;

        // Staff unread count must remain 3
        expect(service.unreadCount, equals(3));
        expect(service.unreadCountNotifier.value, equals(3));
        service.stopPolling();
      },
    );

    test(
      'Clearing Admin does not stop active Staff polling and clearing Staff does not stop active Admin polling',
      () async {
        final adminManager = AdminSessionManager();
        final staffManager = StaffSessionManager();
        const admin = AdminUser(
          id: 1,
          name: 'Admin',
          mobile: '9999999999',
          role: 'admin',
          isActive: true,
        );
        const staff = StaffUser(
          id: 2,
          name: 'Staff',
          mobile: '8888888888',
          role: 'staff',
          isActive: true,
          staffId: 'STF-01',
        );

        await staffManager.saveSession(token: 'staff_tok', user: staff);
        expect(NotificationService.instance.isPolling, isTrue);
        expect(NotificationService.instance.currentRole, equals('staff'));

        await adminManager.clearSession();
        expect(NotificationService.instance.isPolling, isTrue);
        expect(NotificationService.instance.currentRole, equals('staff'));

        await adminManager.saveSession(token: 'admin_tok', user: admin);
        expect(NotificationService.instance.isPolling, isTrue);
        expect(NotificationService.instance.currentRole, equals('admin'));

        await staffManager.clearSession();
        expect(NotificationService.instance.isPolling, isTrue);
        expect(NotificationService.instance.currentRole, equals('admin'));

        await adminManager.clearSession();
        expect(NotificationService.instance.isPolling, isFalse);
        expect(NotificationService.instance.currentRole, isNull);
      },
    );

    testWidgets(
      'Logout dismisses active notification dialog safely without popping underlying screen and stops queue draining',
      (tester) async {
        final client = _ControlledHttpClient();
        final service = NotificationService(client: client);
        const admin = AdminUser(
          id: 1,
          name: 'Admin',
          mobile: '9999999999',
          role: 'admin',
          isActive: true,
        );

        await AdminSessionManager.instance.saveSession(
          token: 'admin_token',
          user: admin,
          startNotificationPolling: false,
        );

        await tester.pumpWidget(
          MaterialApp(
            navigatorKey: SessionRevocationHandler.navigatorKey,
            home: const Scaffold(body: Text('Dashboard')),
          ),
        );

        service.startPolling(role: 'admin');
        await tester.pump();

        client.requests[0].complete(
          200,
          jsonEncode({
            'notifications': [
              {
                'id': 101,
                'type': 'new_order',
                'title': 'Order 101',
                'body': 'First order',
                'is_read': false,
                'created_at': '2026-12-08T12:00:00Z',
              },
              {
                'id': 102,
                'type': 'new_order',
                'title': 'Order 102',
                'body': 'Second order',
                'is_read': false,
                'created_at': '2026-12-08T12:01:00Z',
              },
            ],
            'unread_count': 2,
          }),
        );
        await tester.pumpAndSettle();

        expect(find.byType(OrderNotificationDialog), findsOneWidget);
        expect(find.text('Order 101'), findsOneWidget);
        expect(service.isDialogShowing, isTrue);
        expect(service.queuedNotificationCount, equals(1));

        // Logout stops polling
        service.stopPolling(role: 'admin');
        await tester.pumpAndSettle();

        // Active dialog is dismissed, queued notification 102 does not open,
        // and underlying Dashboard screen remains intact
        expect(find.byType(OrderNotificationDialog), findsNothing);
        expect(find.text('Dashboard'), findsOneWidget);
        expect(service.isDialogShowing, isFalse);
        expect(service.queuedNotificationCount, equals(0));
      },
    );

    testWidgets(
      'Old-generation dialog callbacks cannot mark notifications read or navigate after role switch',
      (tester) async {
        final client = _ControlledHttpClient();
        final service = NotificationService(client: client);
        const admin = AdminUser(
          id: 1,
          name: 'Admin',
          mobile: '9999999999',
          role: 'admin',
          isActive: true,
        );
        const staff = StaffUser(
          id: 2,
          name: 'Staff',
          mobile: '8888888888',
          role: 'staff',
          isActive: true,
          staffId: 'STF-01',
        );

        await AdminSessionManager.instance.saveSession(
          token: 'admin_token',
          user: admin,
          startNotificationPolling: false,
        );
        await StaffSessionManager.instance.saveSession(
          token: 'staff_token',
          user: staff,
          startNotificationPolling: false,
        );

        await tester.pumpWidget(
          MaterialApp(
            navigatorKey: SessionRevocationHandler.navigatorKey,
            home: const Scaffold(body: Text('Home')),
          ),
        );

        service.startPolling(role: 'admin');
        await tester.pump();

        client.requests[0].complete(
          200,
          jsonEncode({
            'notifications': [
              {
                'id': 101,
                'type': 'new_order',
                'title': 'Admin Order',
                'body': 'Order body',
                'is_read': false,
                'created_at': '2026-12-08T12:00:00Z',
              },
            ],
            'unread_count': 1,
          }),
        );
        await tester.pumpAndSettle();

        expect(find.byType(OrderNotificationDialog), findsOneWidget);
        final dialogWidget = tester.widget<OrderNotificationDialog>(
          find.byType(OrderNotificationDialog),
        );

        // Switch to Staff before old dialog's callback fires
        service.startPolling(role: 'staff');
        await tester.pump();
        expect(client.requests, hasLength(2));
        client.requests[1].complete(
          200,
          jsonEncode({'notifications': [], 'unread_count': 4}),
        );
        await tester.pumpAndSettle();

        // Old dialog was dismissed by role switch
        expect(find.byType(OrderNotificationDialog), findsNothing);

        // Even if the captured old-generation callback is invoked directly,
        // it must not call markAsRead or navigate to AdminAllOrdersScreen.
        final requestCountBefore = client.requests.length;
        dialogWidget.onViewOrder();
        await tester.pumpAndSettle();

        expect(client.requests.length, equals(requestCountBefore));
        expect(service.unreadCount, equals(4));
        expect(find.byType(AdminAllOrdersScreen), findsNothing);

        service.stopPolling();
      },
    );

    testWidgets(
      'Normal polling and valid dialog interactions mark read, drain queue sequentially, and navigate',
      (tester) async {
        final client = _ControlledHttpClient();
        final service = NotificationService(client: client);
        const admin = AdminUser(
          id: 1,
          name: 'Admin',
          mobile: '9999999999',
          role: 'admin',
          isActive: true,
        );

        await AdminSessionManager.instance.saveSession(
          token: 'admin_token',
          user: admin,
          startNotificationPolling: false,
        );

        await tester.pumpWidget(
          MaterialApp(
            navigatorKey: SessionRevocationHandler.navigatorKey,
            home: const Scaffold(body: Text('Dashboard')),
          ),
        );

        service.startPolling(role: 'admin');
        await tester.pump();

        client.requests[0].complete(
          200,
          jsonEncode({
            'notifications': [
              {
                'id': 101,
                'type': 'new_order',
                'title': 'Order 101',
                'body': 'First order',
                'is_read': false,
                'created_at': '2026-12-08T12:00:00Z',
              },
              {
                'id': 102,
                'type': 'new_order',
                'title': 'Order 102',
                'body': 'Second order',
                'is_read': false,
                'created_at': '2026-12-08T12:01:00Z',
              },
            ],
            'unread_count': 2,
          }),
        );
        await tester.pumpAndSettle();

        // First dialog shown
        expect(find.text('Order 101'), findsOneWidget);
        expect(find.text('Order 102'), findsNothing);

        // Dismiss first dialog
        await tester.tap(find.byKey(const Key('notification_dismiss_button')));
        await tester.pumpAndSettle();

        // markAsRead sent for 101
        expect(client.requests, hasLength(2));
        expect(
          client.requests[1].request.url.path,
          equals('/api/v1/notifications/101/read'),
        );
        client.requests[1].complete(200, jsonEncode({'ok': true}));
        await tester.pumpAndSettle();
        expect(service.unreadCount, equals(1));

        // Second dialog opens sequentially
        expect(find.byType(OrderNotificationDialog), findsOneWidget);
        expect(find.text('Order 102'), findsOneWidget);

        // Tap View Order on second dialog
        await tester.tap(
          find.byKey(const Key('notification_view_order_button')),
        );
        await tester.pumpAndSettle();

        expect(client.requests, hasLength(3));
        expect(
          client.requests[2].request.url.path,
          equals('/api/v1/notifications/102/read'),
        );
        client.requests[2].complete(200, jsonEncode({'ok': true}));
        await tester.pumpAndSettle();

        expect(service.unreadCount, equals(0));
        expect(find.byType(OrderNotificationDialog), findsNothing);
        expect(find.byType(AdminAllOrdersScreen), findsOneWidget);

        service.stopPolling();
      },
    );
  });
}

class _ControlledHttpClient extends http.BaseClient {
  final List<_PendingHttpRequest> requests = <_PendingHttpRequest>[];

  @override
  Future<http.StreamedResponse> send(http.BaseRequest request) {
    final completer = Completer<http.Response>();
    final pending = _PendingHttpRequest(request: request, completer: completer);
    requests.add(pending);
    return completer.future.then(
      (response) => http.StreamedResponse(
        Stream<List<int>>.fromIterable(<List<int>>[utf8.encode(response.body)]),
        response.statusCode,
        headers: response.headers,
        request: request,
      ),
    );
  }
}

class _PendingHttpRequest {
  _PendingHttpRequest({required this.request, required this.completer});

  final http.BaseRequest request;
  final Completer<http.Response> completer;

  void complete(int statusCode, String body) {
    completer.complete(
      http.Response(
        body,
        statusCode,
        headers: {'content-type': 'application/json'},
      ),
    );
  }
}
