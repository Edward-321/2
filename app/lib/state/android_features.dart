import 'dart:io' show Platform;

import 'package:flutter_riverpod/flutter_riverpod.dart';

/// The OS by Dart's name, injectable for tests.
final operatingSystemProvider = Provider<String>((ref) => Platform.operatingSystem);

/// Android-only system capabilities; iOS capabilities are checked separately.
final androidSystemFeaturesProvider = Provider<bool>(
  (ref) => androidSystemFeaturesOn(ref.watch(operatingSystemProvider)),
);

/// Whether flutter_webrtc has an implementation here, for DSH Remote's direct path.
final webRtcAvailableProvider = Provider<bool>((ref) => webRtcOn(ref.watch(operatingSystemProvider)));

bool androidSystemFeaturesOn(String os) => os == 'android';

bool webRtcOn(String os) => const {'android', 'ios', 'macos', 'windows', 'linux', 'web'}.contains(os);
