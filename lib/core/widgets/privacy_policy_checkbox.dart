import 'package:flutter/material.dart';
import 'package:url_launcher/url_launcher.dart';

/// Official Privacy Policy URL for ScoreOne.
const String privacyPolicyUrl =
    'https://sites.google.com/view/scoreone-privacypolicy?usp=sharing';

/// Signature for launching the Privacy Policy URL (injectable for testing).
typedef PrivacyPolicyUrlLauncher = Future<bool> Function(Uri url);

/// Opens the ScoreOne Privacy Policy URL in the device's default browser.
Future<bool> launchPrivacyPolicyUrl([
  PrivacyPolicyUrlLauncher? customLauncher,
]) async {
  final uri = Uri.parse(privacyPolicyUrl);
  if (customLauncher != null) {
    return customLauncher(uri);
  }
  return launchUrl(
    uri,
    mode: LaunchMode.externalApplication,
  );
}

/// Reusable Privacy Policy agreement checkbox with a clickable hyperlink.
class PrivacyPolicyCheckbox extends StatelessWidget {
  const PrivacyPolicyCheckbox({
    super.key,
    required this.value,
    required this.onChanged,
    this.enabled = true,
    this.checkboxKey,
    this.linkKey,
    this.urlLauncher,
  });

  final bool value;
  final ValueChanged<bool> onChanged;
  final bool enabled;
  final Key? checkboxKey;
  final Key? linkKey;
  final PrivacyPolicyUrlLauncher? urlLauncher;

  static const _labelBlue = Color(0xFF083FA5);
  static const _linkBlue = Color(0xFF0A66D6);

  Future<void> _handleOpenPrivacyPolicy(BuildContext context) async {
    bool launched = false;
    try {
      launched = await launchPrivacyPolicyUrl(urlLauncher);
    } catch (_) {
      launched = false;
    }

    if (!launched && context.mounted) {
      ScaffoldMessenger.of(context).hideCurrentSnackBar();
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('Could not open Privacy Policy'),
          backgroundColor: Colors.redAccent,
        ),
      );
    }
  }

  @override
  Widget build(BuildContext context) {
    return Row(
      crossAxisAlignment: CrossAxisAlignment.center,
      children: [
        Checkbox(
          key: checkboxKey,
          value: value,
          onChanged: enabled ? (checked) => onChanged(checked ?? false) : null,
          activeColor: _linkBlue,
          side: const BorderSide(color: _labelBlue, width: 1.5),
          materialTapTargetSize: MaterialTapTargetSize.shrinkWrap,
          visualDensity: VisualDensity.compact,
        ),
        const SizedBox(width: 6),
        Expanded(
          child: Wrap(
            crossAxisAlignment: WrapCrossAlignment.center,
            children: [
              const Text(
                'I agree to the ',
                style: TextStyle(
                  color: _labelBlue,
                  fontSize: 14,
                  fontWeight: FontWeight.w600,
                ),
              ),
              InkWell(
                key: linkKey,
                onTap: () => _handleOpenPrivacyPolicy(context),
                borderRadius: BorderRadius.circular(4),
                child: const Padding(
                  padding: EdgeInsets.symmetric(vertical: 2),
                  child: Text(
                    'Privacy Policy',
                    style: TextStyle(
                      color: _linkBlue,
                      fontSize: 14,
                      fontWeight: FontWeight.w700,
                      decoration: TextDecoration.underline,
                      decorationColor: _linkBlue,
                    ),
                  ),
                ),
              ),
            ],
          ),
        ),
      ],
    );
  }
}
