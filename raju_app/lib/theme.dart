import 'dart:ui' show ImageFilter;

import 'package:flutter/material.dart';

const rajuTeal = Color(0xff164856);
const rajuGold = Color(0xfff1ba64);
const rajuIvory = Color(0xfff8f5ee);

class FrontPageBackground extends StatelessWidget {
  const FrontPageBackground({super.key, required this.child});
  final Widget child;

  @override
  Widget build(BuildContext context) => DecoratedBox(
    decoration: const BoxDecoration(
      gradient: LinearGradient(
        begin: Alignment.topLeft,
        end: Alignment.bottomRight,
        colors: [Color(0xfffff6ec), Color(0xfff6f7f0), Color(0xffdbece8)],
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
        boxShadow: [BoxShadow(color: Color(0x10234340), blurRadius: 22, offset: Offset(0, 8))],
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
  final colors = ColorScheme.fromSeed(seedColor: rajuTeal).copyWith(
    primary: rajuTeal,
    secondaryContainer: const Color(0xffffe3b7),
    surface: rajuIvory,
  );
  final outline = OutlineInputBorder(
    borderRadius: BorderRadius.circular(16),
    borderSide: BorderSide(color: colors.outlineVariant),
  );
  return ThemeData(
    useMaterial3: true,
    colorScheme: colors,
    scaffoldBackgroundColor: rajuIvory,
    appBarTheme: const AppBarTheme(
      backgroundColor: rajuIvory,
      foregroundColor: rajuTeal,
      elevation: 0,
      titleTextStyle: TextStyle(color: rajuTeal, fontSize: 23, fontWeight: FontWeight.w700),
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
      focusedBorder: outline.copyWith(borderSide: const BorderSide(color: rajuTeal, width: 2)),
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
  Widget build(BuildContext context) => Container(
    width: size,
    height: size,
    decoration: BoxDecoration(
      color: rajuTeal,
      borderRadius: BorderRadius.circular(size / 3.3),
    ),
    child: Icon(Icons.volunteer_activism_rounded, color: rajuGold, size: size * .53),
  );
}
