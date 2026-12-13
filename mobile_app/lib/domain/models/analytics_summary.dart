class HourlyBucket {
  final int hour;
  final int total;
  final int suspicious;

  const HourlyBucket({
    required this.hour,
    required this.total,
    required this.suspicious,
  });

  factory HourlyBucket.fromJson(Map<String, dynamic> json) {
    return HourlyBucket(
      hour: (json['hour'] as num?)?.toInt() ?? 0,
      total: (json['total'] as num?)?.toInt() ?? 0,
      suspicious: (json['suspicious'] as num?)?.toInt() ?? 0,
    );
  }
}

class DailyBucket {
  final String date;
  final String label;
  final int total;
  final int suspicious;

  const DailyBucket({
    required this.date,
    required this.label,
    required this.total,
    required this.suspicious,
  });

  factory DailyBucket.fromJson(Map<String, dynamic> json) {
    return DailyBucket(
      date: json['date'] as String? ?? '',
      label: json['label'] as String? ?? '',
      total: (json['total'] as num?)?.toInt() ?? 0,
      suspicious: (json['suspicious'] as num?)?.toInt() ?? 0,
    );
  }
}

class TagCount {
  final String name;
  final int count;

  const TagCount({required this.name, required this.count});

  factory TagCount.fromJson(Map<String, dynamic> json) {
    return TagCount(
      name: json['name'] as String? ?? '',
      count: (json['count'] as num?)?.toInt() ?? 0,
    );
  }
}

class AnalyticsSummary {
  final int days;
  final int total;
  final int suspicious;
  final int personCount;
  final int vehicleCount;
  final int animalCount;
  final List<HourlyBucket> byHour;
  final List<DailyBucket> byDay;
  final List<TagCount> topTags;

  const AnalyticsSummary({
    required this.days,
    required this.total,
    required this.suspicious,
    required this.personCount,
    required this.vehicleCount,
    required this.animalCount,
    required this.byHour,
    required this.byDay,
    required this.topTags,
  });

  factory AnalyticsSummary.fromJson(Map<String, dynamic> json) {
    final cats = json['by_category'] as Map<String, dynamic>? ?? const {};
    final hours = json['by_hour'] as List<dynamic>? ?? const [];
    final daysList = json['by_day'] as List<dynamic>? ?? const [];
    final tags = json['top_tags'] as List<dynamic>? ?? const [];

    return AnalyticsSummary(
      days: (json['days'] as num?)?.toInt() ?? 7,
      total: (json['total'] as num?)?.toInt() ?? 0,
      suspicious: (json['suspicious'] as num?)?.toInt() ?? 0,
      personCount: (cats['person'] as num?)?.toInt() ?? 0,
      vehicleCount: (cats['vehicle'] as num?)?.toInt() ?? 0,
      animalCount: (cats['animal'] as num?)?.toInt() ?? 0,
      byHour: hours
          .map((e) => HourlyBucket.fromJson(e as Map<String, dynamic>))
          .toList(growable: false),
      byDay: daysList
          .map((e) => DailyBucket.fromJson(e as Map<String, dynamic>))
          .toList(growable: false),
      topTags: tags
          .map((e) => TagCount.fromJson(e as Map<String, dynamic>))
          .toList(growable: false),
    );
  }
}
