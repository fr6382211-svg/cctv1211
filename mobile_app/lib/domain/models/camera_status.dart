class CameraStatus {
  final bool isVercel;
  final bool tunnelActive;
  final bool streamOk;
  final bool recorderOk;
  final bool detectorOk;
  final bool instantAlarm;
  final bool geminiOn;
  final String? lastPerson;
  final int diskFreeGb;
  final int diskTotalGb;
  final int retentionDays;
  final String userEmail;
  final String tailscaleIp;
  final int webPort;
  final int photoCount;
  final int clipCount;
  final int recordingCount;

  const CameraStatus({
    required this.isVercel,
    required this.tunnelActive,
    required this.streamOk,
    required this.recorderOk,
    required this.detectorOk,
    required this.instantAlarm,
    required this.geminiOn,
    required this.lastPerson,
    required this.diskFreeGb,
    required this.diskTotalGb,
    required this.retentionDays,
    required this.userEmail,
    required this.tailscaleIp,
    required this.webPort,
    required this.photoCount,
    required this.clipCount,
    required this.recordingCount,
  });

  factory CameraStatus.fromJson(Map<String, dynamic> json) {
    final isi = json['isi'] as Map<String, dynamic>? ?? const {};
    final foto = isi['foto'] as Map<String, dynamic>? ?? const {};
    final klip = isi['klip'] as Map<String, dynamic>? ?? const {};
    final rek = isi['rekaman'] as Map<String, dynamic>? ?? const {};

    return CameraStatus(
      isVercel: json['is_vercel'] as bool? ?? false,
      tunnelActive: json['tunnel_active'] as bool? ?? false,
      streamOk: json['stream'] as bool? ?? false,
      recorderOk: json['perekam'] as bool? ?? false,
      detectorOk: json['detektor'] as bool? ?? false,
      instantAlarm: json['instant_alarm'] as bool? ?? false,
      geminiOn: json['gemini_on'] as bool? ?? false,
      lastPerson: json['last_person'] as String?,
      diskFreeGb: (json['disk_free_gb'] as num?)?.toInt() ?? 0,
      diskTotalGb: (json['disk_total_gb'] as num?)?.toInt() ?? 0,
      retentionDays: (json['retensi_hari'] as num?)?.toInt() ?? 7,
      userEmail: json['user_email'] as String? ?? '',
      tailscaleIp: json['tailscale_ip'] as String? ?? '',
      webPort: (json['web_port'] as num?)?.toInt() ?? 8000,
      photoCount: (foto['n'] as num?)?.toInt() ?? 0,
      clipCount: (klip['n'] as num?)?.toInt() ?? 0,
      recordingCount: (rek['n'] as num?)?.toInt() ?? 0,
    );
  }

  Map<String, dynamic> toJson() {
    return {
      'is_vercel': isVercel,
      'tunnel_active': tunnelActive,
      'stream': streamOk,
      'perekam': recorderOk,
      'detektor': detectorOk,
      'instant_alarm': instantAlarm,
      'gemini_on': geminiOn,
      'last_person': lastPerson,
      'disk_free_gb': diskFreeGb,
      'disk_total_gb': diskTotalGb,
      'retensi_hari': retentionDays,
      'user_email': userEmail,
      'tailscale_ip': tailscaleIp,
      'web_port': webPort,
    };
  }
}
