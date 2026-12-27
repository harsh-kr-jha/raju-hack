import 'dart:ui' show ImageFilter;

import 'package:flutter/material.dart';

const rajuInk = Color(0xff202448);
const rajuMuted = Color(0xff4d5773);
const rajuAccent = Color(0xff544ba4);
const rajuPaper = Color(0xfff6f7fc);
const rajuLine = Color(0xffd9ddee);
const rajuLavender = Color(0xffece6ff);
const rajuMint = Color(0xffd7f2eb);

class RajuBackdrop extends StatelessWidget {
  const RajuBackdrop({super.key, required this.child});
  final Widget child;

  @override
  Widget build(BuildContext context) => DecoratedBox(
    decoration: const BoxDecoration(
      gradient: LinearGradient(
        begin: Alignment.topLeft,
        end: Alignment.bottomRight,
        colors: [Color(0xfffaf7ff), Color(0xfff6fafb), Color(0xffe1f3ed)],
        stops: [0, .48, 1],
      ),
    ),
    child: child,
  );
}

class FrostedPanel extends StatelessWidget {
  const FrostedPanel({super.key, required this.child});
  final Widget child;

  @override
  Widget build(BuildContext context) {
    const radius = BorderRadius.all(Radius.circular(24));
    return DecoratedBox(
      decoration: const BoxDecoration(
        borderRadius: radius,
        boxShadow: [BoxShadow(color: Color(0x16332967), blurRadius: 22, offset: Offset(0, 8))],
      ),
      child: ClipRRect(
        borderRadius: radius,
        child: BackdropFilter(
          filter: ImageFilter.blur(sigmaX: 14, sigmaY: 14),
          child: Material(
            color: const Color(0xaaffffff),
            shape: const RoundedRectangleBorder(
              borderRadius: radius,
              side: BorderSide(color: Color(0xdeffffff)),
            ),
            child: child,
          ),
        ),
      ),
    );
  }
}

ThemeData rajuTheme() {
  final colors = ColorScheme.fromSeed(seedColor: rajuAccent).copyWith(
    primary: rajuAccent,
    onPrimary: Colors.white,
    primaryContainer: rajuLavender,
    onPrimaryContainer: rajuInk,
    secondaryContainer: rajuMint,
    onSecondaryContainer: const Color(0xff183b35),
    surface: rajuPaper,
    onSurface: rajuInk,
    onSurfaceVariant: rajuMuted,
    outlineVariant: rajuLine,
  );
  final outline = OutlineInputBorder(
    borderRadius: BorderRadius.circular(16),
    borderSide: BorderSide(color: colors.outlineVariant),
  );
  return ThemeData(
    useMaterial3: true,
    colorScheme: colors,
    scaffoldBackgroundColor: rajuPaper,
    appBarTheme: const AppBarTheme(
      backgroundColor: rajuPaper,
      foregroundColor: rajuInk,
      surfaceTintColor: Colors.transparent,
      elevation: 0,
      titleTextStyle: TextStyle(color: rajuInk, fontSize: 22, fontWeight: FontWeight.w700),
    ),
    cardTheme: CardThemeData(
      margin: const EdgeInsets.only(bottom: 12),
      color: Colors.white,
      elevation: 0,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(20),
        side: BorderSide(color: colors.outlineVariant),
      ),
    ),
    inputDecorationTheme: InputDecorationTheme(
      border: outline,
      enabledBorder: outline,
      focusedBorder: outline.copyWith(borderSide: const BorderSide(color: rajuAccent, width: 2)),
      filled: true,
      fillColor: Colors.white,
    ),
    filledButtonTheme: FilledButtonThemeData(
      style: FilledButton.styleFrom(
        minimumSize: const Size(48, 50),
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(16)),
      ),
    ),
    outlinedButtonTheme: OutlinedButtonThemeData(
      style: OutlinedButton.styleFrom(
        minimumSize: const Size(48, 50),
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(16)),
      ),
    ),
  );
}

class RajuMark extends StatelessWidget {
  const RajuMark({super.key, this.size = 44});
  final double size;

  @override
  Widget build(BuildContext context) => ExcludeSemantics(
    child: DecoratedBox(
      decoration: const BoxDecoration(
        shape: BoxShape.circle,
        gradient: RadialGradient(
          center: Alignment(-.55, -.75),
          radius: 1.35,
          colors: [Color(0xffbfb5ff), Color(0xff6a65c4), Color(0xff29305d)],
          stops: [0, .49, 1],
        ),
        border: Border.fromBorderSide(BorderSide(color: Color(0xffd9d2ff))),
        boxShadow: [BoxShadow(color: Color(0x407970d7), blurRadius: 13, offset: Offset(0, 4))],
      ),
      child: SizedBox.square(
        dimension: size,
        child: const CustomPaint(painter: _RajuFace()),
      ),
    ),
  );
}

class _RajuFace extends CustomPainter {
  const _RajuFace();

  @override
  void paint(Canvas canvas, Size size) {
    final center = size.center(Offset.zero);
    final scale = size.shortestSide / 44;
    final ink = Paint()..color = const Color(0xfff6fcff);
    canvas.drawCircle(center + const Offset(-5, -2) * scale, 1.65 * scale, ink);
    canvas.drawCircle(center + const Offset(5, -2) * scale, 1.65 * scale, ink);
    final smile = Path()
      ..moveTo(center.dx - 4 * scale, center.dy + 3 * scale)
      ..quadraticBezierTo(center.dx, center.dy + 8 * scale, center.dx + 4 * scale, center.dy + 3 * scale);
    canvas.drawPath(smile, ink
      ..style = PaintingStyle.stroke
      ..strokeWidth = 1.55 * scale
      ..strokeCap = StrokeCap.round);
  }

  @override
  bool shouldRepaint(covariant _RajuFace oldDelegate) => false;
}

class RajuNote extends StatelessWidget {
  const RajuNote(this.text, {super.key});
  final String text;

  @override
  Widget build(BuildContext context) => Card(
    color: rajuLavender,
    child: Padding(
      padding: const EdgeInsets.all(14),
      child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
        const RajuMark(size: 30),
        const SizedBox(width: 12),
        Expanded(child: Text(text, style: Theme.of(context).textTheme.bodyMedium)),
      ]),
    ),
  );
}
