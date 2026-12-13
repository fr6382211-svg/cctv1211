import 'package:flutter/material.dart';
import '../../core/app_theme.dart';
import 'dashboard_view_model.dart';

class LiveTab extends StatelessWidget {
  final DashboardViewModel viewModel;

  const LiveTab({super.key, required this.viewModel});

  Widget _statusPill(String label, bool ok) {
    final color = ok ? AppTheme.ok : AppTheme.danger;
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
      decoration: BoxDecoration(
        borderRadius: BorderRadius.circular(999),
        border: Border.all(color: color.withValues(alpha: 0.5)),
        color: color.withValues(alpha: 0.12),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Container(
            width: 8,
            height: 8,
            decoration: BoxDecoration(color: color, shape: BoxShape.circle),
          ),
          const SizedBox(width: 6),
          Text(label, style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w600)),
        ],
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: viewModel,
      builder: (context, _) {
        final st = viewModel.status;
        final frame = viewModel.liveFrame;
        final usedRatio = (st != null && st.diskTotalGb > 0)
            ? ((st.diskTotalGb - st.diskFreeGb) / st.diskTotalGb).clamp(0.0, 1.0)
            : 0.0;

        return ListView(
          padding: const EdgeInsets.all(16),
          children: [
            if (st != null)
              Wrap(
                spacing: 8,
                runSpacing: 8,
                children: [
                  _statusPill('Kamera', st.streamOk),
                  _statusPill('Perekam 24J', st.recorderOk),
                  _statusPill('Detektor AI', st.detectorOk),
                  if (st.isVercel) _statusPill('Tunnel Rumah', st.tunnelActive),
                ],
              ),
            const SizedBox(height: 14),
            Card(
              clipBehavior: Clip.antiAlias,
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  AspectRatio(
                    aspectRatio: 16 / 9,
                    child: ColoredBox(
                      color: Colors.black,
                      child: Stack(
                        fit: StackFit.expand,
                        children: [
                          if (frame != null)
                            InteractiveViewer(
                              child: Image.memory(
                                frame,
                                fit: BoxFit.contain,
                                gaplessPlayback: true,
                              ),
                            )
                          else
                            Center(
                              child: Padding(
                                padding: const EdgeInsets.all(16),
                                child: Text(
                                  viewModel.liveError ?? 'Menghubungkan siaran langsung...',
                                  style: const TextStyle(color: Colors.white70),
                                  textAlign: TextAlign.center,
                                ),
                              ),
                            ),
                          Positioned(
                            top: 10,
                            left: 10,
                            child: Container(
                              padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
                              decoration: BoxDecoration(
                                color: Colors.black87,
                                borderRadius: BorderRadius.circular(999),
                              ),
                              child: Row(
                                mainAxisSize: MainAxisSize.min,
                                children: [
                                  Container(
                                    width: 8,
                                    height: 8,
                                    decoration: BoxDecoration(
                                      shape: BoxShape.circle,
                                      color: viewModel.livePaused
                                          ? AppTheme.warn
                                          : (frame != null ? AppTheme.ok : AppTheme.danger),
                                    ),
                                  ),
                                  const SizedBox(width: 6),
                                  Text(
                                    viewModel.livePaused
                                        ? 'JEDA'
                                        : (st?.tunnelActive == true ? 'LIVE TUNNEL' : 'LIVE'),
                                    style: const TextStyle(
                                      color: Colors.white,
                                      fontSize: 11,
                                      fontWeight: FontWeight.bold,
                                    ),
                                  ),
                                ],
                              ),
                            ),
                          ),
                        ],
                      ),
                    ),
                  ),
                  Padding(
                    padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
                    child: Row(
                      mainAxisAlignment: MainAxisAlignment.spaceBetween,
                      children: [
                        Expanded(
                          child: Text(
                            'Orang terakhir: ${st?.lastPerson ?? 'Belum ada'}',
                            style: const TextStyle(fontSize: 12, color: Colors.grey),
                            overflow: TextOverflow.ellipsis,
                          ),
                        ),
                        FilledButton.tonalIcon(
                          onPressed: viewModel.toggleLivePause,
                          icon: Icon(
                            viewModel.livePaused ? Icons.play_arrow_rounded : Icons.pause_rounded,
                            size: 18,
                          ),
                          label: Text(viewModel.livePaused ? 'Lanjutkan' : 'Jeda'),
                        ),
                      ],
                    ),
                  ),
                ],
              ),
            ),
            const SizedBox(height: 14),
            if (st != null) ...[
              Card(
                child: SwitchListTile(
                  secondary: Icon(
                    Icons.notifications_active_rounded,
                    color: st.instantAlarm ? AppTheme.danger : Colors.grey,
                  ),
                  title: const Text(
                    'Mode Siaga Penuh',
                    style: TextStyle(fontWeight: FontWeight.bold, fontSize: 15),
                  ),
                  subtitle: const Text(
                    'Tandai setiap deteksi orang sebagai MENCURIGAKAN & kirim notifikasi.',
                    style: TextStyle(fontSize: 12),
                  ),
                  value: st.instantAlarm,
                  onChanged: viewModel.toggleInstantAlarm,
                ),
              ),
              const SizedBox(height: 12),
              Card(
                child: Padding(
                  padding: const EdgeInsets.all(16),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      const Text(
                        'Penyimpanan & Arsip',
                        style: TextStyle(fontSize: 13, fontWeight: FontWeight.bold),
                      ),
                      const SizedBox(height: 6),
                      Text(
                        '${st.diskFreeGb} GB kosong dari ${st.diskTotalGb} GB · Retensi ${st.retentionDays} hari',
                        style: const TextStyle(fontSize: 13),
                      ),
                      const SizedBox(height: 8),
                      ClipRRect(
                        borderRadius: BorderRadius.circular(999),
                        child: LinearProgressIndicator(
                          value: usedRatio,
                          minHeight: 7,
                          color: usedRatio > 0.9
                              ? AppTheme.danger
                              : (usedRatio > 0.75 ? AppTheme.warn : AppTheme.accent),
                        ),
                      ),
                      const SizedBox(height: 8),
                      Text(
                        '${st.photoCount} foto · ${st.clipCount} klip · ${st.recordingCount} segmen 24 jam',
                        style: const TextStyle(fontSize: 12, color: Colors.grey),
                      ),
                    ],
                  ),
                ),
              ),
            ],
          ],
        );
      },
    );
  }
}
