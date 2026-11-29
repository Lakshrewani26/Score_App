import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:score_app/core/widgets/score_logo.dart';

void main() {
  group('ScoreLogo Widget Tests', () {
    testWidgets(
        'renders ScoreLogo.small with expected dimensions and aspect ratio',
        (tester) async {
      await tester.pumpWidget(
        const MaterialApp(
          home: Scaffold(
            body: Center(
              child: ScoreLogo.small(),
            ),
          ),
        ),
      );

      final sizedBoxFinder = find.byType(SizedBox);
      expect(sizedBoxFinder, findsWidgets);

      final logoFinder = find.byType(ScoreLogo);
      expect(logoFinder, findsOneWidget);

      final imageFinder = find.byType(Image);
      expect(imageFinder, findsOneWidget);

      final Image image = tester.widget(imageFinder);
      expect(image.fit, BoxFit.contain);
      expect((image.image as AssetImage).assetName,
          'assets/images/score_logo.png');

      final logoSize = tester.getSize(logoFinder);
      expect(logoSize.height, closeTo(32.0, 0.1));
      expect(logoSize.width, closeTo(32.0 * ScoreLogo.aspectRatio, 0.1));
      expect(logoSize.width / logoSize.height,
          closeTo(ScoreLogo.aspectRatio, 0.01));
    });

    testWidgets(
        'renders ScoreLogo.medium with expected dimensions and aspect ratio',
        (tester) async {
      await tester.pumpWidget(
        const MaterialApp(
          home: Scaffold(
            body: Center(
              child: ScoreLogo.medium(),
            ),
          ),
        ),
      );

      final logoFinder = find.byType(ScoreLogo);
      expect(logoFinder, findsOneWidget);

      final imageFinder = find.byType(Image);
      expect(imageFinder, findsOneWidget);

      final logoSize = tester.getSize(logoFinder);
      expect(logoSize.height, closeTo(125.0, 0.1));
      expect(logoSize.width, closeTo(125.0 * ScoreLogo.aspectRatio, 0.1));
      expect(logoSize.width / logoSize.height,
          closeTo(ScoreLogo.aspectRatio, 0.01));
    });

    testWidgets(
        'renders ScoreLogo.large with expected dimensions and aspect ratio',
        (tester) async {
      await tester.pumpWidget(
        const MaterialApp(
          home: Scaffold(
            body: Center(
              child: ScoreLogo.large(),
            ),
          ),
        ),
      );

      final logoFinder = find.byType(ScoreLogo);
      expect(logoFinder, findsOneWidget);

      final imageFinder = find.byType(Image);
      expect(imageFinder, findsOneWidget);

      final logoSize = tester.getSize(logoFinder);
      expect(logoSize.height, closeTo(125.0, 0.1));
      expect(logoSize.width, closeTo(125.0 * ScoreLogo.aspectRatio, 0.1));
      expect(logoSize.width / logoSize.height,
          closeTo(ScoreLogo.aspectRatio, 0.01));
    });

    testWidgets('ScoreLogo.custom computes height automatically from width',
        (tester) async {
      const double customWidth = 140.0;
      await tester.pumpWidget(
        const MaterialApp(
          home: Scaffold(
            body: Center(
              child: ScoreLogo.custom(width: customWidth),
            ),
          ),
        ),
      );

      final logoFinder = find.byType(ScoreLogo);
      final logoSize = tester.getSize(logoFinder);

      expect(logoSize.width, closeTo(customWidth, 0.1));
      expect(
          logoSize.height, closeTo(customWidth / ScoreLogo.aspectRatio, 0.1));
      expect(logoSize.width / logoSize.height,
          closeTo(ScoreLogo.aspectRatio, 0.01));
    });

    testWidgets('ScoreLogo.custom computes width automatically from height',
        (tester) async {
      const double customHeight = 60.0;
      await tester.pumpWidget(
        const MaterialApp(
          home: Scaffold(
            body: Center(
              child: ScoreLogo.custom(height: customHeight),
            ),
          ),
        ),
      );

      final logoFinder = find.byType(ScoreLogo);
      final logoSize = tester.getSize(logoFinder);

      expect(logoSize.height, closeTo(customHeight, 0.1));
      expect(
          logoSize.width, closeTo(customHeight * ScoreLogo.aspectRatio, 0.1));
      expect(logoSize.width / logoSize.height,
          closeTo(ScoreLogo.aspectRatio, 0.01));
    });

    testWidgets('handles tight constrained layouts safely without overflow',
        (tester) async {
      await tester.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: SizedBox(
              width: 52,
              height: 52,
              child: Stack(
                alignment: Alignment.center,
                children: const [
                  Center(child: ScoreLogo.medium()),
                ],
              ),
            ),
          ),
        ),
      );

      // Verify no exceptions or overflow occurred
      expect(tester.takeException(), isNull);
      expect(find.byType(ScoreLogo), findsOneWidget);
      expect(find.byType(Image), findsOneWidget);
    });

    testWidgets('handles unconstrained Row and Column placements without error',
        (tester) async {
      await tester.pumpWidget(
        const MaterialApp(
          home: Scaffold(
            body: Column(
              children: [
                Row(
                  children: [
                    ScoreLogo.small(),
                    ScoreLogo.medium(),
                  ],
                ),
                ScoreLogo.large(),
              ],
            ),
          ),
        ),
      );

      expect(tester.takeException(), isNull);
      expect(find.byType(ScoreLogo), findsNWidgets(3));
      expect(find.byType(Image), findsNWidgets(3));
    });

    testWidgets(
        'scales down proportionally under narrow-width constraint without distortion',
        (tester) async {
      const double narrowWidth = 120.0;
      await tester.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: Center(
              child: ConstrainedBox(
                constraints: const BoxConstraints(maxWidth: narrowWidth),
                child: const ScoreLogo.large(),
              ),
            ),
          ),
        ),
      );

      expect(tester.takeException(), isNull);
      final logoFinder = find.byType(ScoreLogo);
      final logoSize = tester.getSize(logoFinder);

      expect(logoSize.width, closeTo(narrowWidth, 0.1));
      expect(
          logoSize.height, closeTo(narrowWidth / ScoreLogo.aspectRatio, 0.1));
      expect(logoSize.width / logoSize.height,
          closeTo(ScoreLogo.aspectRatio, 0.01));
      expect(logoSize.width, lessThanOrEqualTo(narrowWidth));
    });

    testWidgets(
        'scales down proportionally under short-height constraint without distortion',
        (tester) async {
      const double shortHeight = 45.0;
      await tester.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: Center(
              child: ConstrainedBox(
                constraints: const BoxConstraints(maxHeight: shortHeight),
                child: const ScoreLogo.large(),
              ),
            ),
          ),
        ),
      );

      expect(tester.takeException(), isNull);
      final logoFinder = find.byType(ScoreLogo);
      final logoSize = tester.getSize(logoFinder);

      expect(logoSize.height, closeTo(shortHeight, 0.1));
      expect(logoSize.width, closeTo(shortHeight * ScoreLogo.aspectRatio, 0.1));
      expect(logoSize.width / logoSize.height,
          closeTo(ScoreLogo.aspectRatio, 0.01));
      expect(logoSize.height, lessThanOrEqualTo(shortHeight));
    });

    testWidgets('respects combined width and height constraints simultaneously',
        (tester) async {
      // Case A: Width is more restrictive than height
      await tester.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: Center(
              child: ConstrainedBox(
                constraints: const BoxConstraints(
                  maxWidth: 100.0,
                  maxHeight: 100.0,
                ),
                child: const ScoreLogo.large(),
              ),
            ),
          ),
        ),
      );

      expect(tester.takeException(), isNull);
      final logoFinderA = find.byType(ScoreLogo);
      final sizeA = tester.getSize(logoFinderA);

      expect(sizeA.width, closeTo(100.0, 0.1));
      expect(sizeA.height, closeTo(100.0 / ScoreLogo.aspectRatio, 0.1));
      expect(sizeA.width, lessThanOrEqualTo(100.0));
      expect(sizeA.height, lessThanOrEqualTo(100.0));
      expect(sizeA.width / sizeA.height, closeTo(ScoreLogo.aspectRatio, 0.01));

      // Case B: Height is more restrictive than width
      await tester.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: Center(
              child: ConstrainedBox(
                constraints: const BoxConstraints(
                  maxWidth: 250.0,
                  maxHeight: 40.0,
                ),
                child: const ScoreLogo.large(),
              ),
            ),
          ),
        ),
      );

      expect(tester.takeException(), isNull);
      final logoFinderB = find.byType(ScoreLogo);
      final sizeB = tester.getSize(logoFinderB);

      expect(sizeB.height, closeTo(40.0, 0.1));
      expect(sizeB.width, closeTo(40.0 * ScoreLogo.aspectRatio, 0.1));
      expect(sizeB.width, lessThanOrEqualTo(250.0));
      expect(sizeB.height, lessThanOrEqualTo(40.0));
      expect(sizeB.width / sizeB.height, closeTo(ScoreLogo.aspectRatio, 0.01));
    });

    testWidgets(
        'normal unconstrained rendering never enlarges logo beyond target size',
        (tester) async {
      // 1. UnconstrainedBox provides completely unbounded constraints (infinity)
      await tester.pumpWidget(
        const MaterialApp(
          home: Scaffold(
            body: Center(
              child: UnconstrainedBox(
                child: ScoreLogo.large(),
              ),
            ),
          ),
        ),
      );

      expect(tester.takeException(), isNull);
      final logoFinder = find.byType(ScoreLogo);
      final logoSize = tester.getSize(logoFinder);

      expect(logoSize.height, closeTo(ScoreLogo.largeDimensions.height, 0.1));
      expect(logoSize.width, closeTo(ScoreLogo.largeDimensions.width, 0.1));
      expect(logoSize.width / logoSize.height,
          closeTo(ScoreLogo.aspectRatio, 0.01));

      // 2. Constraints much larger than targetSize never cause enlargement
      await tester.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: Center(
              child: ConstrainedBox(
                constraints: const BoxConstraints(
                  maxWidth: 600.0,
                  maxHeight: 600.0,
                ),
                child: const ScoreLogo.large(),
              ),
            ),
          ),
        ),
      );

      expect(tester.takeException(), isNull);
      final boundedSize = tester.getSize(logoFinder);
      expect(
          boundedSize.height, closeTo(ScoreLogo.largeDimensions.height, 0.1));
      expect(boundedSize.width, closeTo(ScoreLogo.largeDimensions.width, 0.1));
      expect(boundedSize.width / boundedSize.height,
          closeTo(ScoreLogo.aspectRatio, 0.01));
    });
  });
}
