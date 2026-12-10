import 'dart:math' as math;
import 'package:flutter/material.dart';

import '../../../core/services/customer_api.dart';
import '../../../core/services/customer_session_manager.dart';
import '../../../core/widgets/score_logo.dart';
import '../home/customer_home_screen.dart';
import '../../welcome/welcome_screen.dart';

class CustomerProfileScreen extends StatefulWidget {
  const CustomerProfileScreen({
    super.key,
    this.sessionManager,
    this.customerApi,
  });

  final CustomerSessionManager? sessionManager;
  final CustomerApi? customerApi;

  @override
  State<CustomerProfileScreen> createState() => _CustomerProfileScreenState();
}

class _CustomerProfileScreenState extends State<CustomerProfileScreen> {
  static const _royalBlue = Color(0xFF083FA5);
  static const _cardBorderBlue = Color(0xFFCBEBFF);
  static const _destructiveRed = Color(0xFFC62828);
  static const _destructiveBorder = Color(0xFFFECACA);
  static const _destructiveBg = Color(0xFFFFEBEE);

  bool _isDeletingAccount = false;

  CustomerSessionManager get _session =>
      widget.sessionManager ?? CustomerSessionManager.instance;

  late final CustomerApi _api =
      widget.customerApi ?? CustomerApi(sessionManager: _session);

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: SafeArea(
        top: false,
        bottom: false,
        child: LayoutBuilder(
          builder: (context, constraints) {
            final width = constraints.maxWidth;
            final height = constraints.maxHeight;
            final contentWidth = math.min(width * 0.92, 420.0);

            return Stack(
              fit: StackFit.expand,
              children: [
                const SizedBox.expand(),
                SingleChildScrollView(
                  physics: const BouncingScrollPhysics(),
                  child: ConstrainedBox(
                    constraints: BoxConstraints(minHeight: height - 70),
                    child: Padding(
                      padding: const EdgeInsets.symmetric(horizontal: 16),
                      child: Center(
                        child: SizedBox(
                          width: contentWidth,
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              SizedBox(height: height * 0.055),
                              const Center(
                                child: ScoreLogo.custom(height: 58),
                              ),
                              const SizedBox(height: 16),
                              const Text(
                                'Profile',
                                style: TextStyle(
                                  color: _royalBlue,
                                  fontSize: 32,
                                  fontWeight: FontWeight.w800,
                                  height: 1.1,
                                ),
                              ),
                              const SizedBox(height: 4),
                              const Text(
                                'Your account details',
                                style: TextStyle(
                                  color: _royalBlue,
                                  fontSize: 16,
                                  fontWeight: FontWeight.w600,
                                  height: 1.2,
                                ),
                              ),
                              const SizedBox(height: 16),
                              _buildNameCard(),
                              const SizedBox(height: 16),
                              _buildAccountDetailsCard(),
                              const SizedBox(height: 16),
                              _buildLogoutCard(),
                              const SizedBox(height: 16),
                              _buildDeleteAccountCard(),
                              const SizedBox(height: 24),
                            ],
                          ),
                        ),
                      ),
                    ),
                  ),
                ),
              ],
            );
          },
        ),
      ),
      bottomNavigationBar: _buildBottomNavigationBar(context),
    );
  }

  Widget _buildNameCard() {
    return Container(
      width: double.infinity,
      decoration: BoxDecoration(
        color: Colors.white,
        borderRadius: BorderRadius.circular(20),
        border: Border.all(color: _cardBorderBlue, width: 1.5),
        boxShadow: const [
          BoxShadow(
            color: Color(0x1F0755B5),
            blurRadius: 18,
            spreadRadius: 1,
            offset: Offset(0, 6),
          ),
        ],
      ),
      child: ClipRRect(
        borderRadius: BorderRadius.circular(20),
        child: Stack(
          children: [
            Positioned(
              left: 0,
              right: 0,
              bottom: 0,
              height: 45,
              child: CustomPaint(
                painter: _CardBottomWavePainter(),
              ),
            ),
            Padding(
              padding: const EdgeInsets.symmetric(horizontal: 18, vertical: 16),
              child: Row(
                children: [
                  Container(
                    width: 56,
                    height: 56,
                    decoration: const BoxDecoration(
                      shape: BoxShape.circle,
                      color: Color(0xFFD4F0FF),
                    ),
                    child: const Icon(
                      Icons.person_rounded,
                      color: Color(0xFF0755C7),
                      size: 32,
                    ),
                  ),
                  const SizedBox(width: 16),
                  Expanded(
                    child: Text(
                      _session.currentUser?.name.isNotEmpty == true
                          ? _session.currentUser!.name
                          : 'Customer',
                      style: const TextStyle(
                        color: _royalBlue,
                        fontSize: 26,
                        fontWeight: FontWeight.w800,
                      ),
                    ),
                  ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildAccountDetailsCard() {
    return Container(
      width: double.infinity,
      decoration: BoxDecoration(
        color: Colors.white,
        borderRadius: BorderRadius.circular(20),
        border: Border.all(color: _cardBorderBlue, width: 1.5),
        boxShadow: const [
          BoxShadow(
            color: Color(0x1F0755B5),
            blurRadius: 18,
            spreadRadius: 1,
            offset: Offset(0, 6),
          ),
        ],
      ),
      child: ClipRRect(
        borderRadius: BorderRadius.circular(20),
        child: Stack(
          children: [
            Positioned(
              left: 0,
              right: 0,
              bottom: 0,
              height: 50,
              child: CustomPaint(
                painter: _CardBottomWavePainter(),
              ),
            ),
            Padding(
              padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 12),
              child: Column(
                children: [
                  _buildDetailRow(
                    icon: Icons.smartphone_rounded,
                    label: 'Phone Number',
                    value: _session.currentUser?.mobile.isNotEmpty == true
                        ? _session.currentUser!.mobile
                        : 'Not available',
                  ),
                  const _RowDivider(),
                  _buildDetailRow(
                    icon: Icons.two_wheeler_rounded,
                    label: 'Segment',
                    value: _session.currentUser?.segment?.isNotEmpty == true
                        ? _session.currentUser!.segment!
                        : 'Not available',
                  ),
                  const _RowDivider(),
                  _buildDetailRow(
                    icon: Icons.location_on_rounded,
                    label: 'State',
                    value: _session.currentUser?.state?.isNotEmpty == true
                        ? _session.currentUser!.state!
                        : 'Not available',
                  ),
                  const _RowDivider(),
                  _buildDetailRow(
                    icon: Icons.location_city_rounded,
                    label: 'City',
                    value: _session.currentUser?.city?.isNotEmpty == true
                        ? _session.currentUser!.city!
                        : 'Not available',
                  ),
                  const _RowDivider(),
                  _buildDetailRow(
                    icon: Icons.person_pin_circle_rounded,
                    label: 'Address',
                    value: 'Not available',
                  ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildDetailRow({
    required IconData icon,
    required String label,
    required String value,
  }) {
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 8),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.center,
        children: [
          Container(
            width: 44,
            height: 44,
            decoration: const BoxDecoration(
              shape: BoxShape.circle,
              color: Color(0xFFD4F0FF),
            ),
            child: Icon(
              icon,
              color: const Color(0xFF0755C7),
              size: 24,
            ),
          ),
          const SizedBox(width: 14),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              mainAxisSize: MainAxisSize.min,
              children: [
                Text(
                  label,
                  style: const TextStyle(
                    color: Color(0xFF0077D4),
                    fontSize: 13,
                    fontWeight: FontWeight.w600,
                  ),
                ),
                const SizedBox(height: 2),
                Text(
                  value,
                  style: const TextStyle(
                    color: _royalBlue,
                    fontSize: 16,
                    fontWeight: FontWeight.w800,
                    height: 1.25,
                  ),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildLogoutCard() {
    return Container(
      width: double.infinity,
      decoration: BoxDecoration(
        color: Colors.white,
        borderRadius: BorderRadius.circular(18),
        border: Border.all(color: _cardBorderBlue, width: 1.5),
        boxShadow: const [
          BoxShadow(
            color: Color(0x1F0755B5),
            blurRadius: 14,
            offset: Offset(0, 4),
          ),
        ],
      ),
      child: ClipRRect(
        borderRadius: BorderRadius.circular(18),
        child: Stack(
          children: [
            Positioned(
              left: 0,
              right: 0,
              bottom: 0,
              height: 30,
              child: CustomPaint(
                painter: _CardBottomWavePainter(),
              ),
            ),
            Material(
              color: Colors.transparent,
              child: InkWell(
                onTap: () async {
                  await _session.clearSession();
                  if (!mounted) return;
                  Navigator.of(context).pushAndRemoveUntil(
                    MaterialPageRoute(
                      builder: (_) => const WelcomeScreen(),
                    ),
                    (route) => false,
                  );
                },
                child: Padding(
                  padding:
                      const EdgeInsets.symmetric(horizontal: 16, vertical: 14),
                  child: Row(
                    children: [
                      Container(
                        width: 44,
                        height: 44,
                        decoration: const BoxDecoration(
                          shape: BoxShape.circle,
                          color: Color(0xFFD4F0FF),
                        ),
                        child: const Icon(
                          Icons.logout_rounded,
                          color: Color(0xFF0755C7),
                          size: 24,
                        ),
                      ),
                      const SizedBox(width: 14),
                      const Expanded(
                        child: Text(
                          'Logout',
                          style: TextStyle(
                            color: _royalBlue,
                            fontSize: 16,
                            fontWeight: FontWeight.w800,
                          ),
                        ),
                      ),
                      const Icon(
                        Icons.chevron_right_rounded,
                        color: Color(0xFF0755C7),
                        size: 24,
                      ),
                    ],
                  ),
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildDeleteAccountCard() {
    return Container(
      width: double.infinity,
      decoration: BoxDecoration(
        color: Colors.white,
        borderRadius: BorderRadius.circular(18),
        border: Border.all(color: _destructiveBorder, width: 1.5),
        boxShadow: const [
          BoxShadow(
            color: Color(0x14C62828),
            blurRadius: 14,
            offset: Offset(0, 4),
          ),
        ],
      ),
      child: ClipRRect(
        borderRadius: BorderRadius.circular(18),
        child: Material(
          color: Colors.transparent,
          child: InkWell(
            key: const Key('delete_account_card'),
            onTap: _isDeletingAccount ? null : _showDeleteAccountDialog,
            child: Padding(
              padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 14),
              child: Row(
                children: [
                  Container(
                    width: 44,
                    height: 44,
                    decoration: const BoxDecoration(
                      shape: BoxShape.circle,
                      color: _destructiveBg,
                    ),
                    child: const Icon(
                      Icons.delete_forever_rounded,
                      color: _destructiveRed,
                      size: 24,
                    ),
                  ),
                  const SizedBox(width: 14),
                  const Expanded(
                    child: Text(
                      'Delete Account',
                      style: TextStyle(
                        color: _destructiveRed,
                        fontSize: 16,
                        fontWeight: FontWeight.w800,
                      ),
                    ),
                  ),
                  if (_isDeletingAccount)
                    const SizedBox(
                      width: 20,
                      height: 20,
                      child: CircularProgressIndicator(
                        strokeWidth: 2,
                        color: _destructiveRed,
                      ),
                    )
                  else
                    const Icon(
                      Icons.chevron_right_rounded,
                      color: _destructiveRed,
                      size: 24,
                    ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }

  bool _isInvalidSessionError(CustomerApiException error) {
    final status = error.statusCode;
    if (status != 401 && status != 403) return false;
    final lower = error.message.toLowerCase();
    return lower.contains('no longer exists') ||
        lower.contains('deactivated') ||
        lower.contains('expired') ||
        lower.contains('invalid authentication') ||
        lower.contains('not authenticated') ||
        lower.contains('credentials were not provided') ||
        lower.contains('another device') ||
        lower.contains('session revoked');
  }

  String _friendlyDeleteErrorMessage(CustomerApiException error) {
    if (error.statusCode == null) {
      if (error.message.toLowerCase().contains('timed out')) {
        return 'Connection timed out. Please check your network and try again.';
      }
      return 'Unable to reach the server. Please check your connection and try again.';
    }
    if (error.statusCode == 409) {
      return 'Your account could not be deleted right now. Please try again later.';
    }
    if (error.statusCode != null && error.statusCode! >= 500) {
      return 'A server error occurred while deleting your account. Please try again.';
    }
    return 'Unable to delete your account right now. Please try again.';
  }

  Future<void> _showDeleteAccountDialog() async {
    if (_isDeletingAccount) return;

    var acknowledged = false;
    var isSubmitting = false;
    String? dialogError;

    await showDialog<void>(
      context: context,
      barrierDismissible: false,
      builder: (dialogContext) {
        return StatefulBuilder(
          builder: (ctx, setDialogState) {
            return PopScope(
              canPop: !isSubmitting,
              child: AlertDialog(
                key: const Key('delete_account_dialog'),
                shape: RoundedRectangleBorder(
                  borderRadius: BorderRadius.circular(18),
                ),
                title: const Text(
                  'Delete Account?',
                  style: TextStyle(
                    color: _destructiveRed,
                    fontWeight: FontWeight.w800,
                  ),
                ),
                content: SingleChildScrollView(
                  child: Column(
                    mainAxisSize: MainAxisSize.min,
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      const Text(
                        'Deleting your account is permanent and cannot be undone. '
                        'Your profile and personal details will be removed. '
                        'Some past transaction or points records may need to be '
                        'retained in anonymized form for business records. '
                        'You will no longer be able to sign in to this account.',
                        style: TextStyle(
                          fontSize: 14,
                          height: 1.4,
                          color: Color(0xFF1E293B),
                        ),
                      ),
                      const SizedBox(height: 12),
                      InkWell(
                        onTap: isSubmitting
                            ? null
                            : () {
                                setDialogState(() {
                                  acknowledged = !acknowledged;
                                });
                              },
                        borderRadius: BorderRadius.circular(8),
                        child: Row(
                          crossAxisAlignment: CrossAxisAlignment.center,
                          children: [
                            Checkbox(
                              key: const Key('delete_account_ack_checkbox'),
                              value: acknowledged,
                              activeColor: _destructiveRed,
                              onChanged: isSubmitting
                                  ? null
                                  : (value) {
                                      setDialogState(() {
                                        acknowledged = value ?? false;
                                      });
                                    },
                            ),
                            const Expanded(
                              child: Text(
                                'I understand that this action is permanent.',
                                style: TextStyle(
                                  fontSize: 13.5,
                                  fontWeight: FontWeight.w600,
                                  color: Color(0xFF0F172A),
                                ),
                              ),
                            ),
                          ],
                        ),
                      ),
                      if (dialogError != null) ...[
                        const SizedBox(height: 10),
                        Container(
                          width: double.infinity,
                          padding: const EdgeInsets.all(10),
                          decoration: BoxDecoration(
                            color: _destructiveBg,
                            borderRadius: BorderRadius.circular(10),
                            border: Border.all(color: _destructiveBorder),
                          ),
                          child: Text(
                            dialogError!,
                            style: const TextStyle(
                              color: _destructiveRed,
                              fontSize: 13,
                              fontWeight: FontWeight.w600,
                            ),
                          ),
                        ),
                      ],
                    ],
                  ),
                ),
                actions: [
                  TextButton(
                    onPressed: isSubmitting
                        ? null
                        : () => Navigator.of(dialogContext).pop(),
                    child: const Text('Cancel'),
                  ),
                  ElevatedButton(
                    key: const Key('confirm_delete_account_button'),
                    style: ElevatedButton.styleFrom(
                      backgroundColor: _destructiveRed,
                      foregroundColor: Colors.white,
                      disabledBackgroundColor: const Color(0xFFE2E8F0),
                      disabledForegroundColor: const Color(0xFF94A3B8),
                    ),
                    onPressed: (!acknowledged || isSubmitting)
                        ? null
                        : () async {
                            if (_isDeletingAccount || isSubmitting) return;
                            setState(() => _isDeletingAccount = true);
                            setDialogState(() {
                              isSubmitting = true;
                              dialogError = null;
                            });

                            try {
                              await _api.deleteAccount();
                              await _session.clearSession();
                              if (!mounted) return;
                              final messenger =
                                  ScaffoldMessenger.maybeOf(context);
                              Navigator.of(context).pushAndRemoveUntil(
                                MaterialPageRoute(
                                  builder: (_) => const WelcomeScreen(),
                                ),
                                (route) => false,
                              );
                              messenger?.hideCurrentSnackBar();
                              messenger?.showSnackBar(
                                const SnackBar(
                                  content: Text(
                                    'Your account has been deleted.',
                                  ),
                                ),
                              );
                            } on CustomerApiException catch (error) {
                              if (_isInvalidSessionError(error)) {
                                await _session.clearSession();
                                if (!mounted) return;
                                final messenger =
                                    ScaffoldMessenger.maybeOf(context);
                                Navigator.of(context).pushAndRemoveUntil(
                                  MaterialPageRoute(
                                    builder: (_) => const WelcomeScreen(),
                                  ),
                                  (route) => false,
                                );
                                messenger?.hideCurrentSnackBar();
                                messenger?.showSnackBar(
                                  const SnackBar(
                                    content: Text(
                                      'Your session is no longer valid. Please sign in again.',
                                    ),
                                    backgroundColor: _destructiveRed,
                                  ),
                                );
                                return;
                              }

                              if (dialogContext.mounted) {
                                setDialogState(() {
                                  isSubmitting = false;
                                  dialogError =
                                      _friendlyDeleteErrorMessage(error);
                                });
                              }
                            } catch (_) {
                              if (dialogContext.mounted) {
                                setDialogState(() {
                                  isSubmitting = false;
                                  dialogError =
                                      'Unable to delete your account right now. Please try again.';
                                });
                              }
                            } finally {
                              if (mounted) {
                                setState(() => _isDeletingAccount = false);
                              }
                            }
                          },
                    child: isSubmitting
                        ? const SizedBox(
                            width: 18,
                            height: 18,
                            child: CircularProgressIndicator(
                              strokeWidth: 2,
                              color: Colors.white,
                            ),
                          )
                        : const Text('Delete My Account'),
                  ),
                ],
              ),
            );
          },
        );
      },
    );
  }

  Widget _buildBottomNavigationBar(BuildContext context) {
    return Container(
      height: 68,
      decoration: const BoxDecoration(
        color: Colors.white,
        border: Border(
          top: BorderSide(color: Color(0xFFE2E8F0), width: 1.2),
        ),
        boxShadow: [
          BoxShadow(
            color: Color(0x0F000000),
            blurRadius: 10,
            offset: Offset(0, -2),
          ),
        ],
      ),
      child: Row(
        children: [
          Expanded(
            child: InkWell(
              onTap: () {
                if (Navigator.of(context).canPop()) {
                  Navigator.of(context).pop();
                } else {
                  Navigator.of(context).pushReplacement(
                    MaterialPageRoute(
                      builder: (_) => const CustomerHomeScreen(),
                    ),
                  );
                }
              },
              child: Column(
                mainAxisAlignment: MainAxisAlignment.center,
                children: const [
                  Spacer(),
                  Icon(
                    Icons.home_outlined,
                    color: Color(0xFF8A98A8),
                    size: 26,
                  ),
                  SizedBox(height: 2),
                  Text(
                    'Home',
                    style: TextStyle(
                      color: Color(0xFF8A98A8),
                      fontSize: 12,
                      fontWeight: FontWeight.w600,
                    ),
                  ),
                  Spacer(),
                  SizedBox(height: 3.5),
                ],
              ),
            ),
          ),
          Expanded(
            child: InkWell(
              onTap: () {
                // Already on Profile, do nothing
              },
              child: Column(
                mainAxisAlignment: MainAxisAlignment.center,
                children: [
                  const Spacer(),
                  const Icon(
                    Icons.person_rounded,
                    color: _royalBlue,
                    size: 26,
                  ),
                  const SizedBox(height: 2),
                  const Text(
                    'Profile',
                    style: TextStyle(
                      color: _royalBlue,
                      fontSize: 12,
                      fontWeight: FontWeight.w800,
                    ),
                  ),
                  const Spacer(),
                  Container(
                    width: 46,
                    height: 3.5,
                    decoration: BoxDecoration(
                      color: _royalBlue,
                      borderRadius: BorderRadius.circular(2),
                    ),
                  ),
                ],
              ),
            ),
          ),
        ],
      ),
    );
  }
}

class _RowDivider extends StatelessWidget {
  const _RowDivider();

  @override
  Widget build(BuildContext context) {
    return Container(
      width: double.infinity,
      height: 1,
      color: const Color(0xFFE2F3FF),
    );
  }
}

class _CardBottomWavePainter extends CustomPainter {
  @override
  void paint(Canvas canvas, Size size) {
    final wavePaint = Paint()
      ..color = const Color(0xFFD0F0FF).withAlpha(120)
      ..style = PaintingStyle.fill;

    final path = Path()
      ..moveTo(0, size.height * 0.5)
      ..quadraticBezierTo(
        size.width * 0.3,
        size.height * 0.1,
        size.width * 0.6,
        size.height * 0.6,
      )
      ..quadraticBezierTo(
        size.width * 0.85,
        size.height * 0.9,
        size.width,
        size.height * 0.4,
      )
      ..lineTo(size.width, size.height)
      ..lineTo(0, size.height)
      ..close();

    canvas.drawPath(path, wavePaint);
  }

  @override
  bool shouldRepaint(covariant CustomPainter oldDelegate) => false;
}
