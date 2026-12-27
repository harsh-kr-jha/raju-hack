import 'package:flutter/material.dart';

import 'languages.dart';
import 'theme.dart';

class WelcomePage extends StatelessWidget {
  const WelcomePage({
    super.key,
    required this.busy,
    required this.onCaretaker,
    required this.onReceiver,
    this.onRetry,
    this.problem,
  });

  final bool busy;
  final VoidCallback onCaretaker;
  final VoidCallback onReceiver;
  final VoidCallback? onRetry;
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
                  ClipRRect(
                    borderRadius: BorderRadius.circular(28),
                    child: AspectRatio(
                      aspectRatio: 1.95,
                      child: Image.asset(
                        'assets/welcome_family.jpg',
                        fit: BoxFit.cover,
                        alignment: const Alignment(0, -.40),
                        excludeFromSemantics: true,
                      ),
                    ),
                  ),
                  const SizedBox(height: 22),
                  Text(
                    'Hi, I’m Raju.',
                    style: theme.textTheme.displaySmall?.copyWith(
                      color: rajuInk,
                      fontSize: 39,
                      fontWeight: FontWeight.w800,
                      height: 1.04,
                      letterSpacing: -1.5,
                    ),
                  ),
                  const SizedBox(height: 9),
                  Text('I speak your language.', style: theme.textTheme.titleMedium?.copyWith(
                    color: const Color(0xff313958), fontWeight: FontWeight.w600)),
                  const SizedBox(height: 4),
                  Text('Thanks to Sarvam AI', style: theme.textTheme.bodySmall?.copyWith(
                    color: rajuMuted)),
                  const SizedBox(height: 20),
                  _RoleCard(
                    icon: Icons.favorite_border_rounded,
                    tint: rajuLavender,
                    title: 'For my parent',
                    subtitle: 'I’ll check in and share the updates they choose.',
                    onTap: busy ? null : onCaretaker,
                  ),
                  const SizedBox(height: 10),
                  _RoleCard(
                    icon: Icons.chat_bubble_outline_rounded,
                    tint: rajuMint,
                    title: 'For me',
                    subtitle: 'Talk to me anytime about your day.',
                    onTap: busy ? null : onReceiver,
                  ),
                  const SizedBox(height: 4),
                  Center(child: TextButton(
                    onPressed: busy ? null : onReceiver,
                    child: const Text('राजू से बात करें', locale: Locale('hi')),
                  )),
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
