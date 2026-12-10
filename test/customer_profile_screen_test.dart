import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:score_app/core/services/customer_api.dart';
import 'package:score_app/core/services/customer_session_manager.dart';
import 'package:score_app/features/customer/home/customer_home_screen.dart';
import 'package:score_app/features/customer/profile/customer_profile_screen.dart';
import 'package:score_app/features/welcome/welcome_screen.dart';

class _FakeCustomerApi extends CustomerApi {
  _FakeCustomerApi({
    super.sessionManager,
    this.onDeleteAccount,
  });

  final Future<CustomerAccountDeleteResponse> Function()? onDeleteAccount;
  int deleteCallCount = 0;

  @override
  Future<CustomerAccountDeleteResponse> deleteAccount({String? token}) async {
    deleteCallCount++;
    if (onDeleteAccount != null) {
      return onDeleteAccount!();
    }
    return const CustomerAccountDeleteResponse(
      action: 'deleted',
      message: 'Account deleted successfully.',
    );
  }
}

Future<CustomerSessionManager> _createAuthenticatedSession() async {
  final session = CustomerSessionManager(
    tokenStorage: InMemoryCustomerTokenStorage(),
  );
  await session.saveSession(
    token: 'test_token_123',
    user: const CustomerUser(
      id: 42,
      name: 'Jane Doe',
      mobile: '9876543210',
      role: 'customer',
      segment: '2W',
      state: 'Maharashtra',
      city: 'Mumbai',
    ),
  );
  return session;
}

void main() {
  testWidgets(
      'displays CustomerProfileScreen with all required UI elements and no points summary',
      (WidgetTester tester) async {
    tester.view.physicalSize = const Size(1080, 2280);
    tester.view.devicePixelRatio = 3;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);

    await tester.pumpWidget(
      const MaterialApp(
        home: CustomerProfileScreen(),
      ),
    );
    await tester.pumpAndSettle();

    // 1. Top Header
    expect(find.text('Profile'), findsWidgets);
    expect(find.text('Your account details'), findsOneWidget);

    // 2. Profile Name Card
    expect(find.text('Customer'), findsOneWidget);

    // 3. Account Details Card
    expect(find.text('Phone Number'), findsOneWidget);
    expect(find.text('Not available'), findsNWidgets(5));
    expect(find.text('Segment'), findsOneWidget);
    expect(find.text('State'), findsOneWidget);
    expect(find.text('City'), findsOneWidget);
    expect(find.text('Address'), findsOneWidget);

    // 4. Points Summary Card is removed (available on dedicated Customer Balance screen)
    expect(find.text('Total Points\nAwarded'), findsNothing);
    expect(find.text('Total Points\nSpent'), findsNothing);
    expect(find.text('Remaining\nBalance'), findsNothing);

    // 5. Logout Card
    expect(find.text('Logout'), findsOneWidget);

    // 6. Bottom Navigation Bar
    expect(find.text('Home'), findsOneWidget);

    // 7. Verify Change Password is NOT present
    expect(find.text('Change Password'), findsNothing);

    // 8. Verify no layout overflow
    expect(tester.takeException(), isNull);
  });

  testWidgets(
      'renders populated CustomerUser details without points summary card',
      (WidgetTester tester) async {
    tester.view.physicalSize = const Size(1080, 2280);
    tester.view.devicePixelRatio = 3;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);

    final sessionManager = CustomerSessionManager(
      tokenStorage: InMemoryCustomerTokenStorage(),
    );
    await sessionManager.saveSession(
      token: 'test_token',
      user: const CustomerUser(
        id: 42,
        name: 'Jane Doe',
        mobile: '9876543210',
        role: 'customer',
        segment: '2W',
        state: 'Maharashtra',
        city: 'Mumbai',
      ),
    );

    await tester.pumpWidget(
      MaterialApp(
        home: CustomerProfileScreen(sessionManager: sessionManager),
      ),
    );
    await tester.pumpAndSettle();

    // Verify customer details
    expect(find.text('Jane Doe'), findsOneWidget);
    expect(find.text('9876543210'), findsOneWidget);
    expect(find.text('2W'), findsOneWidget);
    expect(find.text('Maharashtra'), findsOneWidget);
    expect(find.text('Mumbai'), findsOneWidget);
    expect(find.text('Not available'), findsOneWidget); // Address only

    // Verify points summary does not exist
    expect(find.text('Total Points\nAwarded'), findsNothing);
    expect(find.text('Total Points\nSpent'), findsNothing);
    expect(find.text('Remaining\nBalance'), findsNothing);

    // Verify Logout and bottom navigation still exist
    expect(find.text('Logout'), findsOneWidget);
    expect(find.text('Home'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets(
      'renders cleanly on smaller mobile screen without overflow and logout accessible',
      (WidgetTester tester) async {
    tester.view.physicalSize = const Size(360, 640);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);

    await tester.pumpWidget(
      const MaterialApp(
        home: CustomerProfileScreen(),
      ),
    );
    await tester.pumpAndSettle();

    expect(find.text('Profile'), findsWidgets);
    expect(find.text('Your account details'), findsOneWidget);
    expect(find.text('Total Points\nAwarded'), findsNothing);
    expect(find.text('Total Points\nSpent'), findsNothing);
    expect(find.text('Remaining\nBalance'), findsNothing);

    final logoutFinder = find.text('Logout');
    await tester.ensureVisible(logoutFinder);
    await tester.pumpAndSettle();
    expect(logoutFinder, findsOneWidget);

    expect(tester.takeException(), isNull);
  });

  testWidgets('navigates Customer Home -> Profile -> Customer Home',
      (WidgetTester tester) async {
    tester.view.physicalSize = const Size(1080, 2280);
    tester.view.devicePixelRatio = 3;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);

    await tester.pumpWidget(
      const MaterialApp(
        home: CustomerHomeScreen(),
      ),
    );
    await tester.pumpAndSettle();

    // Verify Home screen loaded
    expect(find.byType(CustomerHomeScreen), findsOneWidget);

    // Tap Profile tab
    await tester.tap(find.text('Profile'));
    await tester.pumpAndSettle();

    // Verify Profile screen opened
    expect(find.byType(CustomerProfileScreen), findsOneWidget);
    expect(find.text('Your account details'), findsOneWidget);

    // Tap Home tab
    await tester.tap(find.text('Home'));
    await tester.pumpAndSettle();

    // Verify returned to CustomerHomeScreen
    expect(find.byType(CustomerHomeScreen), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets(
      'navigates Customer Profile -> Logout -> WelcomeScreen clearing navigation stack',
      (WidgetTester tester) async {
    tester.view.physicalSize = const Size(1080, 2280);
    tester.view.devicePixelRatio = 3;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);

    await tester.pumpWidget(
      const MaterialApp(
        home: CustomerProfileScreen(),
      ),
    );
    await tester.pumpAndSettle();

    expect(find.byType(CustomerProfileScreen), findsOneWidget);

    // Ensure Logout is visible and tap button
    final logoutFinder = find.text('Logout');
    await tester.ensureVisible(logoutFinder);
    await tester.pumpAndSettle();
    await tester.tap(logoutFinder);
    await tester.pumpAndSettle();

    // Verify WelcomeScreen is displayed
    expect(find.byType(WelcomeScreen), findsOneWidget);
    expect(find.byType(CustomerProfileScreen), findsNothing);
    expect(tester.takeException(), isNull);
  });

  group('CustomerProfileScreen Delete Account', () {
    testWidgets(
        'shows Delete Account card and opens confirmation dialog with disabled confirm button',
        (WidgetTester tester) async {
      tester.view.physicalSize = const Size(1080, 2280);
      tester.view.devicePixelRatio = 3;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);

      final session = await _createAuthenticatedSession();
      final fakeApi = _FakeCustomerApi(sessionManager: session);

      await tester.pumpWidget(
        MaterialApp(
          home: CustomerProfileScreen(
            sessionManager: session,
            customerApi: fakeApi,
          ),
        ),
      );
      await tester.pumpAndSettle();

      final deleteCard = find.byKey(const Key('delete_account_card'));
      await tester.ensureVisible(deleteCard);
      await tester.pumpAndSettle();
      expect(deleteCard, findsOneWidget);
      expect(find.text('Delete Account'), findsOneWidget);

      await tester.tap(deleteCard);
      await tester.pumpAndSettle();

      expect(find.byKey(const Key('delete_account_dialog')), findsOneWidget);
      expect(find.text('Delete Account?'), findsOneWidget);
      expect(
        find.text('I understand that this action is permanent.'),
        findsOneWidget,
      );

      final confirmButton = tester.widget<ElevatedButton>(
        find.byKey(const Key('confirm_delete_account_button')),
      );
      expect(confirmButton.onPressed, isNull);

      // Cancel closes dialog without calling API
      await tester.tap(find.text('Cancel'));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('delete_account_dialog')), findsNothing);
      expect(fakeApi.deleteCallCount, 0);
      expect(session.isAuthenticated, isTrue);
    });

    testWidgets('renders Delete Account without overflow on 360x640 screen',
        (WidgetTester tester) async {
      tester.view.physicalSize = const Size(360, 640);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);

      final session = await _createAuthenticatedSession();
      final fakeApi = _FakeCustomerApi(sessionManager: session);

      await tester.pumpWidget(
        MaterialApp(
          home: CustomerProfileScreen(
            sessionManager: session,
            customerApi: fakeApi,
          ),
        ),
      );
      await tester.pumpAndSettle();

      final deleteCard = find.byKey(const Key('delete_account_card'));
      await tester.ensureVisible(deleteCard);
      await tester.pumpAndSettle();
      expect(deleteCard, findsOneWidget);
      expect(tester.takeException(), isNull);
    });

    testWidgets(
        'shows loading indicator and prevents duplicate API calls while pending',
        (WidgetTester tester) async {
      tester.view.physicalSize = const Size(1080, 2280);
      tester.view.devicePixelRatio = 3;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);

      final completer = Completer<CustomerAccountDeleteResponse>();
      final session = await _createAuthenticatedSession();
      final fakeApi = _FakeCustomerApi(
        sessionManager: session,
        onDeleteAccount: () => completer.future,
      );

      await tester.pumpWidget(
        MaterialApp(
          home: CustomerProfileScreen(
            sessionManager: session,
            customerApi: fakeApi,
          ),
        ),
      );
      await tester.pumpAndSettle();

      final deleteCard = find.byKey(const Key('delete_account_card'));
      await tester.ensureVisible(deleteCard);
      await tester.tap(deleteCard);
      await tester.pumpAndSettle();

      await tester.tap(find.byKey(const Key('delete_account_ack_checkbox')));
      await tester.pumpAndSettle();

      final confirmFinder =
          find.byKey(const Key('confirm_delete_account_button'));
      await tester.tap(confirmFinder);
      await tester.pump();

      // Loading indicator visible and button disabled against duplicate taps
      expect(find.byType(CircularProgressIndicator), findsWidgets);
      await tester.tap(confirmFinder, warnIfMissed: false);
      await tester.pump();
      expect(fakeApi.deleteCallCount, 1);

      completer.complete(
        const CustomerAccountDeleteResponse(
          action: 'deleted',
          message: 'Account deleted successfully.',
        ),
      );
      await tester.pumpAndSettle();

      expect(find.byType(WelcomeScreen), findsOneWidget);
      expect(session.isAuthenticated, isFalse);
    });

    for (final action in ['deleted', 'anonymized']) {
      testWidgets(
          'clears session and navigates to WelcomeScreen on $action success',
          (WidgetTester tester) async {
        tester.view.physicalSize = const Size(1080, 2280);
        tester.view.devicePixelRatio = 3;
        addTearDown(tester.view.resetPhysicalSize);
        addTearDown(tester.view.resetDevicePixelRatio);

        final session = await _createAuthenticatedSession();
        final fakeApi = _FakeCustomerApi(
          sessionManager: session,
          onDeleteAccount: () async => CustomerAccountDeleteResponse(
            action: action,
            message: 'Done',
          ),
        );

        await tester.pumpWidget(
          MaterialApp(
            home: CustomerProfileScreen(
              sessionManager: session,
              customerApi: fakeApi,
            ),
          ),
        );
        await tester.pumpAndSettle();

        final deleteCard = find.byKey(const Key('delete_account_card'));
        await tester.ensureVisible(deleteCard);
        await tester.tap(deleteCard);
        await tester.pumpAndSettle();

        await tester.tap(find.byKey(const Key('delete_account_ack_checkbox')));
        await tester.pumpAndSettle();

        await tester
            .tap(find.byKey(const Key('confirm_delete_account_button')));
        await tester.pumpAndSettle();

        expect(fakeApi.deleteCallCount, 1);
        expect(session.isAuthenticated, isFalse);
        expect(await session.getToken(), isNull);
        expect(find.byType(WelcomeScreen), findsOneWidget);
        expect(find.byType(CustomerProfileScreen), findsNothing);
        expect(find.text('Your account has been deleted.'), findsOneWidget);
      });
    }

    testWidgets(
        'network failure preserves session and keeps user on profile screen',
        (WidgetTester tester) async {
      tester.view.physicalSize = const Size(1080, 2280);
      tester.view.devicePixelRatio = 3;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);

      final session = await _createAuthenticatedSession();
      final fakeApi = _FakeCustomerApi(
        sessionManager: session,
        onDeleteAccount: () async => throw const CustomerApiException(
          'Network error: Connection refused',
        ),
      );

      await tester.pumpWidget(
        MaterialApp(
          home: CustomerProfileScreen(
            sessionManager: session,
            customerApi: fakeApi,
          ),
        ),
      );
      await tester.pumpAndSettle();

      final deleteCard = find.byKey(const Key('delete_account_card'));
      await tester.ensureVisible(deleteCard);
      await tester.tap(deleteCard);
      await tester.pumpAndSettle();

      await tester.tap(find.byKey(const Key('delete_account_ack_checkbox')));
      await tester.pumpAndSettle();

      await tester.tap(find.byKey(const Key('confirm_delete_account_button')));
      await tester.pumpAndSettle();

      expect(session.isAuthenticated, isTrue);
      expect(await session.getToken(), 'test_token_123');
      expect(find.byType(CustomerProfileScreen), findsOneWidget);
      expect(
        find.text(
          'Unable to reach the server. Please check your connection and try again.',
        ),
        findsOneWidget,
      );
    });

    for (final statusCode in [409, 500]) {
      testWidgets('HTTP $statusCode preserves session and shows error',
          (WidgetTester tester) async {
        tester.view.physicalSize = const Size(1080, 2280);
        tester.view.devicePixelRatio = 3;
        addTearDown(tester.view.resetPhysicalSize);
        addTearDown(tester.view.resetDevicePixelRatio);

        final session = await _createAuthenticatedSession();
        final fakeApi = _FakeCustomerApi(
          sessionManager: session,
          onDeleteAccount: () async => throw CustomerApiException(
            'Backend failure',
            statusCode: statusCode,
          ),
        );

        await tester.pumpWidget(
          MaterialApp(
            home: CustomerProfileScreen(
              sessionManager: session,
              customerApi: fakeApi,
            ),
          ),
        );
        await tester.pumpAndSettle();

        final deleteCard = find.byKey(const Key('delete_account_card'));
        await tester.ensureVisible(deleteCard);
        await tester.tap(deleteCard);
        await tester.pumpAndSettle();

        await tester.tap(find.byKey(const Key('delete_account_ack_checkbox')));
        await tester.pumpAndSettle();

        await tester
            .tap(find.byKey(const Key('confirm_delete_account_button')));
        await tester.pumpAndSettle();

        expect(session.isAuthenticated, isTrue);
        expect(find.byType(CustomerProfileScreen), findsOneWidget);
        expect(find.byKey(const Key('delete_account_dialog')), findsOneWidget);
      });
    }

    testWidgets(
        'invalid session response clears stale session and returns to WelcomeScreen',
        (WidgetTester tester) async {
      tester.view.physicalSize = const Size(1080, 2280);
      tester.view.devicePixelRatio = 3;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);

      final session = await _createAuthenticatedSession();
      final fakeApi = _FakeCustomerApi(
        sessionManager: session,
        onDeleteAccount: () async => throw const CustomerApiException(
          'User account no longer exists',
          statusCode: 401,
        ),
      );

      await tester.pumpWidget(
        MaterialApp(
          home: CustomerProfileScreen(
            sessionManager: session,
            customerApi: fakeApi,
          ),
        ),
      );
      await tester.pumpAndSettle();

      final deleteCard = find.byKey(const Key('delete_account_card'));
      await tester.ensureVisible(deleteCard);
      await tester.tap(deleteCard);
      await tester.pumpAndSettle();

      await tester.tap(find.byKey(const Key('delete_account_ack_checkbox')));
      await tester.pumpAndSettle();

      await tester.tap(find.byKey(const Key('confirm_delete_account_button')));
      await tester.pumpAndSettle();

      expect(session.isAuthenticated, isFalse);
      expect(await session.getToken(), isNull);
      expect(find.byType(WelcomeScreen), findsOneWidget);
      expect(find.byType(CustomerProfileScreen), findsNothing);
    });
  });
}
