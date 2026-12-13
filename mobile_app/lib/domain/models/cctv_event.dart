import 'dart:convert';

class CctvEvent {
  final String uid;
  final String detectedAt;
  final String category;
  final String label;
  final double confidence;
  final List<String> colors;
  final bool suspicious;
  final List<String> reasons;
  final int? estHeightCm;
  final String aiSummary;
  final String aiAgeRange;
  final String photoUrl;
  final String clipUrl;

  const CctvEvent({
    required this.uid,
    required this.detectedAt,
    required this.category,
    required this.label,
    required this.confidence,
    required this.colors,
    required this.suspicious,
    required this.reasons,
    required this.estHeightCm,
    required this.aiSummary,
    required this.aiAgeRange,
    required this.photoUrl,
    required this.clipUrl,
  });

  factory CctvEvent.fromJson(Map<String, dynamic> json) {
    final rawColors = json['colors'] as List<dynamic>? ?? const [];
    final rawReasons = json['reasons'] as List<dynamic>? ?? const [];
    return CctvEvent(
      uid: json['uid'] as String? ?? '',
      detectedAt: json['detected_at'] as String? ?? '',
      category: json['category'] as String? ?? 'person',
      label: json['label'] as String? ?? 'Orang',
      confidence: (json['confidence'] as num?)?.toDouble() ?? 0.0,
      colors: rawColors.map((e) => e.toString()).toList(growable: false),
      suspicious: json['suspicious'] as bool? ?? false,
      reasons: rawReasons.map((e) => e.toString()).toList(growable: false),
      estHeightCm: (json['est_height_cm'] as num?)?.toInt(),
      aiSummary: json['ai_summary'] as String? ?? '',
      aiAgeRange: json['ai_age_range'] as String? ?? '',
      photoUrl: json['photo_url'] as String? ?? '',
      clipUrl: json['clip_url'] as String? ?? '',
    );
  }

  Map<String, dynamic> toJson() {
    return {
      'uid': uid,
      'detected_at': detectedAt,
      'category': category,
      'label': label,
      'confidence': confidence,
      'colors': colors,
      'suspicious': suspicious,
      'reasons': reasons,
      'est_height_cm': estHeightCm,
      'ai_summary': aiSummary,
      'ai_age_range': aiAgeRange,
      'photo_url': photoUrl,
      'clip_url': clipUrl,
    };
  }
}

class PagedEvents {
  final List<CctvEvent> items;
  final int total;
  final bool hasMore;

  const PagedEvents({
    required this.items,
    required this.total,
    required this.hasMore,
  });
}

/// Fungsi top-level untuk mem-parsing daftar kejadian di background isolate menggunakan `compute()`.
PagedEvents parseCctvEvents(String responseBody) {
  final map = jsonDecode(responseBody) as Map<String, dynamic>;
  final rawItems = map['items'] as List<dynamic>? ?? const [];
  final items = rawItems
      .map((item) => CctvEvent.fromJson(item as Map<String, dynamic>))
      .toList(growable: false);
  return PagedEvents(
    items: items,
    total: (map['total'] as num?)?.toInt() ?? items.length,
    hasMore: map['has_more'] as bool? ?? false,
  );
}
