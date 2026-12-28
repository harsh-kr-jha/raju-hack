import 'package:flutter/material.dart';

import 'languages.dart';
import 'theme.dart';

class WelcomePage extends StatelessWidget {
  const WelcomePage({
    super.key,
    required this.busy,
    required this.onBuildHome,
    required this.onEnterHome,
    this.onRetry,
    this.onSignOut,
    this.problem,
  });

  final bool busy;
  final VoidCallback onBuildHome;
  final VoidCallback onEnterHome;
  final VoidCallback? onRetry;
  final VoidCallback? onSignOut;
  final String? problem;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Scaffold(
      body: RajuBackdrop(
        child: SafeArea(
          child: Center(
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 520),
              child: ListView(
                padding: const EdgeInsets.fromLTRB(20, 12, 20, 24),
                children: [
                  Row(
                    children: [
                      const RajuMark(),
                      const SizedBox(width: 11),
                      Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                        Text('Raju', style: theme.textTheme.titleLarge?.copyWith(
                          color: rajuInk, fontWeight: FontWeight.w800, height: 1.05)),
                        Text('AI companion', style: theme.textTheme.labelMedium?.copyWith(
                          color: rajuMuted)),
                      ])),
                      TextButton.icon(
                        onPressed: () => showChatLanguages(context),
                        icon: const Icon(Icons.language_rounded, size: 19),
                        label: Text('${ChatLanguage.all.length} languages'),
                      ),
                    ],
                  ),
                  const SizedBox(height: 20),
                  Container(
                    padding: const EdgeInsets.fromLTRB(18, 16, 4, 0),
                    decoration: BoxDecoration(
                      color: rajuLavender,
                      borderRadius: BorderRadius.circular(28),
                    ),
                    child: Row(
                      crossAxisAlignment: CrossAxisAlignment.end,
                      children: [
                        Expanded(
                          child: Padding(
                            padding: const EdgeInsets.only(bottom: 20),
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                Text('Hi, I’m Raju.',
                                  style: theme.textTheme.headlineMedium?.copyWith(
                                    color: rajuInk, fontWeight: FontWeight.w800, height: 1.1)),
                                const SizedBox(height: 8),
                                Text('Let’s talk in your language.',
                                  style: theme.textTheme.bodyLarge?.copyWith(color: rajuInk)),
                                const SizedBox(height: 8),
                                Text('Thanks to Sarvam AI',
                                  style: theme.textTheme.bodySmall?.copyWith(color: rajuMuted)),
                              ],
                            ),
                          ),
                        ),
                        Expanded(child: Image.asset(rajuMascotAsset,
                          height: 180, fit: BoxFit.contain,
                          alignment: Alignment.bottomCenter, excludeFromSemantics: true)),
                      ],
                    ),
                  ),
                  const SizedBox(height: 24),
                  _RoleCard(
                    icon: Icons.group_add_outlined,
                    tint: rajuLavender,
                    title: 'Build Home',
                    subtitle: 'For family members. Set up a home and invite your parents.',
                    onTap: busy ? null : onBuildHome,
                  ),
                  const SizedBox(height: 12),
                  _RoleCard(
                    icon: Icons.door_front_door_outlined,
                    tint: rajuMint,
                    title: 'Enter into a Home',
                    subtitle: 'For parents. Use your invited mobile number to talk to Raju.',
                    onTap: busy ? null : onEnterHome,
                  ),
                  if (onSignOut != null)
                    TextButton(
                      onPressed: busy ? null : onSignOut,
                      child: const Text('Use a different mobile number'),
                    ),
                  if (busy) const LinearProgressIndicator(),
                  if (problem != null)
                    Text(problem!, style: TextStyle(color: theme.colorScheme.error)),
                  if (onRetry != null)
                    TextButton(
                      onPressed: busy ? null : onRetry,
                      child: const Text('Retry connection'),
                    ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }
}

class _RoleCard extends StatelessWidget {
  const _RoleCard({
    required this.icon,
    required this.tint,
    required this.title,
    required this.subtitle,
    required this.onTap,
  });

  final IconData icon;
  final Color tint;
  final String title;
  final String subtitle;
  final VoidCallback? onTap;

  @override
  Widget build(BuildContext context) => FrostedPanel(
    child: ListTile(
      contentPadding: const EdgeInsets.symmetric(horizontal: 13, vertical: 5),
      leading: Container(
        width: 45,
        height: 45,
        decoration: BoxDecoration(color: tint, borderRadius: BorderRadius.circular(15)),
        child: Icon(icon, size: 24, color: rajuAccent),
      ),
      title: Text(title, style: const TextStyle(fontWeight: FontWeight.w700)),
      subtitle: Text(subtitle),
      trailing: const Icon(Icons.arrow_forward_rounded, size: 21, color: rajuAccent),
      onTap: onTap,
      enabled: onTap != null,
    ),
  );
}
