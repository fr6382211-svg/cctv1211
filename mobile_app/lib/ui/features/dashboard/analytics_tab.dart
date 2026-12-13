import 'dart:math' as math;
import 'package:flutter/material.dart';
import '../../core/app_theme.dart';
import 'dashboard_view_model.dart';

class AnalyticsTab extends StatelessWidget {
  final DashboardViewModel viewModel;

  const AnalyticsTab({super.key, required this.viewModel});

  Widget _kpiCard(String label, String value, {Color? valueColor}) {
    return Expanded(
      child: Card(
        child: Padding(
          padding: const EdgeInsets.all(12),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(label, style: const TextStyle(fontSize: 11, color: Colors.grey)),
              const SizedBox(height: 4),
              Text(
                value,
                style: TextStyle(
                  fontSize: 20,
                  fontWeight: FontWeight.bold,
                  color: valueColor,
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: viewModel,
      builder: (context, _) {
        final an = viewModel.analytics;
        if (viewModel.loadingAnalytics && an == null) {
          return const Center(child: CircularProgressIndicator());
        }
        if (an == null) {
          return Center(
            child: OutlinedButton(
              onPressed: () => viewModel.loadAnalytics(),
              child: const Text('Muat Ulang Analitik'),
            ),
          );
        }

        final maxHour = an.byHour.fold<int>(1, (m, e) => math.max(m, e.total));
        final maxTag = an.topTags.fold<int>(1, (m, e) => math.max(m, e.count));

        return ListView(
          padding: const EdgeInsets.all(16),
          children: [
            Wrap(
              spacing: 8,
              children: [7, 14, 30].map((d) {
                return ChoiceChip(
                  label: Text('$d Hari'),
                  selected: viewModel.analyticsDays == d,
                  onSelected: (_) => viewModel.loadAnalytics(days: d),
                );
              }).toList(),
            ),
            const SizedBox(height: 12),
            Row(
              children: [
                _kpiCard('Total Kejadian', '${an.total}'),
                const SizedBox(width: 10),
                _kpiCard('Mencurigakan', '${an.suspicious}', valueColor: AppTheme.danger),
              ],
            ),
            const SizedBox(height: 10),
            Row(
              children: [
                _kpiCard('Orang', '${an.personCount}'),
                const SizedBox(width: 10),
                _kpiCard('Kendaraan / Hewan', '${an.vehicleCount + an.animalCount}'),
              ],
            ),
            const SizedBox(height: 14),
            Card(
              child: Padding(
                padding: const EdgeInsets.all(16),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    const Text(
                      'Aktivitas per Jam (00:00 – 23:00)',
                      style: TextStyle(fontWeight: FontWeight.bold, fontSize: 15),
                    ),
                    const SizedBox(height: 4),
                    const Text(
                      'Biru = total kejadian, Merah = mencurigakan',
                      style: TextStyle(fontSize: 12, color: Colors.grey),
                    ),
                    const SizedBox(height: 16),
                    SizedBox(
                      height: 140,
                      child: Row(
                        crossAxisAlignment: CrossAxisAlignment.end,
                        children: an.byHour.map((b) {
                          final totalH = (b.total / maxHour) * 110;
                          final susH = b.total > 0 ? (b.suspicious / b.total) * totalH : 0.0;
                          return Expanded(
                            child: Padding(
                              padding: const EdgeInsets.symmetric(horizontal: 1.5),
                              child: Column(
                                mainAxisAlignment: MainAxisAlignment.end,
                                children: [
                                  Container(
                                    height: math.max(2, totalH),
                                    decoration: BoxDecoration(
                                      color: AppTheme.accent.withValues(alpha: 0.45),
                                      borderRadius: const BorderRadius.vertical(
                                        top: Radius.circular(4),
                                      ),
                                    ),
                                    alignment: Alignment.bottomCenter,
                                    child: Container(
                                      height: susH,
                                      color: AppTheme.danger,
                                    ),
                                  ),
                                  const SizedBox(height: 4),
                                  if (b.hour % 3 == 0)
                                    Text(
                                      b.hour.toString().padLeft(2, '0'),
                                      style: const TextStyle(fontSize: 9, color: Colors.grey),
                                    )
                                  else
                                    const SizedBox(height: 11),
                                ],
                              ),
                            ),
                          );
                        }).toList(),
                      ),
                    ),
                  ],
                ),
              ),
            ),
            const SizedBox(height: 14),
            Card(
              child: Padding(
                padding: const EdgeInsets.all(16),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    const Text(
                      'Warna & Ciri Terbanyak',
                      style: TextStyle(fontWeight: FontWeight.bold, fontSize: 15),
                    ),
                    const SizedBox(height: 12),
                    if (an.topTags.isEmpty)
                      const Text(
                        'Belum ada data warna/ciri pada periode ini.',
                        style: TextStyle(fontSize: 13, color: Colors.grey),
                      )
                    else
                      ...an.topTags.map((t) {
                        final isWarn = t.name.startsWith('⚠️');
                        return Padding(
                          padding: const EdgeInsets.only(bottom: 10),
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Row(
                                mainAxisAlignment: MainAxisAlignment.spaceBetween,
                                children: [
                                  Expanded(
                                    child: Text(t.name, style: const TextStyle(fontSize: 12)),
                                  ),
                                  Text(
                                    '${t.count}',
                                    style: const TextStyle(
                                      fontSize: 12,
                                      fontWeight: FontWeight.bold,
                                    ),
                                  ),
                                ],
                              ),
                              const SizedBox(height: 4),
                              ClipRRect(
                                borderRadius: BorderRadius.circular(999),
                                child: LinearProgressIndicator(
                                  value: t.count / maxTag,
                                  minHeight: 6,
                                  color: isWarn ? AppTheme.danger : AppTheme.accent,
                                ),
                              ),
                            ],
                          ),
                        );
                      }),
                  ],
                ),
              ),
            ),
          ],
        );
      },
    );
  }
}
