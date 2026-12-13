import 'dart:async';
import 'package:flutter/material.dart';
import 'package:url_launcher/url_launcher.dart';
import '../../../domain/models/cctv_event.dart';
import '../../core/app_theme.dart';
import 'dashboard_view_model.dart';

class EventsTab extends StatefulWidget {
  final DashboardViewModel viewModel;

  const EventsTab({super.key, required this.viewModel});

  @override
  State<EventsTab> createState() => _EventsTabState();
}

class _EventsTabState extends State<EventsTab> {
  final _searchCtrl = TextEditingController();
  Timer? _debounce;

  @override
  void initState() {
    super.initState();
    _searchCtrl.text = widget.viewModel.searchQuery;
  }

  @override
  void dispose() {
    _debounce?.cancel();
    _searchCtrl.dispose();
    super.dispose();
  }

  void _onSearchChanged(String val) {
    _debounce?.cancel();
    _debounce = Timer(const Duration(milliseconds: 350), () {
      widget.viewModel.setSearchQuery(val);
    });
  }

  Future<void> _openMediaUrl(String rawUrl) async {
    final full = widget.viewModel.resolveUrl(rawUrl);
    if (full.isEmpty) return;
    final uri = Uri.parse(full);
    await launchUrl(uri, mode: LaunchMode.externalApplication);
  }

  Widget _buildEventCard(BuildContext context, CctvEvent e) {
    final vm = widget.viewModel;
    final photoUrl = vm.resolveUrl(e.photoUrl);
    final needHeaders = !e.photoUrl.startsWith('http');
    final badgeColor = e.suspicious
        ? AppTheme.danger
        : (e.category == 'vehicle'
            ? AppTheme.warn
            : (e.category == 'animal' ? Colors.lightBlue : AppTheme.ok));

    final chips = <Widget>[
      for (final r in e.reasons)
        _miniBadge(r, isDanger: true),
      for (final c in e.colors)
        _miniBadge(c),
      if (e.estHeightCm != null)
        _miniBadge('~${e.estHeightCm} cm'),
      if (e.aiAgeRange.isNotEmpty && e.aiAgeRange != 'Tidak jelas')
        _miniBadge('Usia: ${e.aiAgeRange}'),
    ];

    return Card(
      clipBehavior: Clip.antiAlias,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(16),
        side: BorderSide(
          color: e.suspicious ? AppTheme.danger : const Color(0xFF252F42),
          width: e.suspicious ? 1.4 : 1.0,
        ),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          if (photoUrl.isNotEmpty)
            AspectRatio(
              aspectRatio: 16 / 9,
              child: Stack(
                fit: StackFit.expand,
                children: [
                  Image.network(
                    photoUrl,
                    headers: needHeaders ? vm.mediaHeaders : null,
                    fit: BoxFit.cover,
                    errorBuilder: (_, __, ___) => const ColoredBox(
                      color: Colors.black54,
                      child: Center(child: Icon(Icons.broken_image_outlined)),
                    ),
                  ),
                  Positioned(
                    top: 8,
                    left: 8,
                    child: Container(
                      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
                      decoration: BoxDecoration(
                        color: badgeColor,
                        borderRadius: BorderRadius.circular(6),
                      ),
                      child: Text(
                        e.suspicious ? 'MENCURIGAKAN' : e.label.toUpperCase(),
                        style: const TextStyle(
                          color: Colors.white,
                          fontSize: 10,
                          fontWeight: FontWeight.bold,
                        ),
                      ),
                    ),
                  ),
                ],
              ),
            ),
          Padding(
            padding: const EdgeInsets.all(12),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  mainAxisAlignment: MainAxisAlignment.spaceBetween,
                  children: [
                    Expanded(
                      child: Text(
                        e.detectedAt.replaceFirst('T', ' ').split('.').first,
                        style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 13),
                      ),
                    ),
                    Text(
                      '${(e.confidence * 100).round()}%',
                      style: const TextStyle(fontSize: 12, color: Colors.grey),
                    ),
                  ],
                ),
                if (chips.isNotEmpty) ...[
                  const SizedBox(height: 8),
                  Wrap(spacing: 6, runSpacing: 6, children: chips),
                ],
                if (e.aiSummary.isNotEmpty) ...[
                  const SizedBox(height: 8),
                  Container(
                    width: double.infinity,
                    padding: const EdgeInsets.all(9),
                    decoration: BoxDecoration(
                      color: Colors.white.withValues(alpha: 0.04),
                      borderRadius: BorderRadius.circular(8),
                    ),
                    child: Text(
                      e.aiSummary,
                      style: const TextStyle(fontSize: 12, color: Colors.white70),
                    ),
                  ),
                ],
                const SizedBox(height: 8),
                Row(
                  mainAxisAlignment: MainAxisAlignment.end,
                  children: [
                    if (e.clipUrl.isNotEmpty)
                      TextButton.icon(
                        onPressed: () => _openMediaUrl(e.clipUrl),
                        icon: const Icon(Icons.play_circle_outline, size: 18),
                        label: const Text('Putar Klip'),
                      ),
                    TextButton.icon(
                      onPressed: () => vm.deleteEvent(e.uid),
                      icon: const Icon(Icons.delete_outline, size: 18, color: AppTheme.danger),
                      label: const Text('Hapus', style: TextStyle(color: AppTheme.danger)),
                    ),
                  ],
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }

  Widget _miniBadge(String text, {bool isDanger = false}) {
    final c = isDanger ? AppTheme.danger : Colors.blueGrey;
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 3),
      decoration: BoxDecoration(
        color: c.withValues(alpha: 0.16),
        borderRadius: BorderRadius.circular(6),
        border: Border.all(color: c.withValues(alpha: 0.45)),
      ),
      child: Text(
        text,
        style: TextStyle(
          fontSize: 11,
          fontWeight: isDanger ? FontWeight.w600 : FontWeight.normal,
          color: isDanger ? Colors.redAccent : null,
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: widget.viewModel,
      builder: (context, _) {
        final vm = widget.viewModel;
        return Column(
          children: [
            Padding(
              padding: const EdgeInsets.fromLTRB(16, 12, 16, 6),
              child: TextField(
                controller: _searchCtrl,
                onChanged: _onSearchChanged,
                decoration: InputDecoration(
                  hintText: 'Cari warna, objek, usia, malam...',
                  prefixIcon: const Icon(Icons.search_rounded),
                  isDense: true,
                  suffixIcon: _searchCtrl.text.isNotEmpty
                      ? IconButton(
                          icon: const Icon(Icons.clear_rounded),
                          onPressed: () {
                            _searchCtrl.clear();
                            vm.setSearchQuery('');
                          },
                        )
                      : null,
                ),
              ),
            ),
            SingleChildScrollView(
              scrollDirection: Axis.horizontal,
              padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 4),
              child: Row(
                children: [
                  FilterChip(
                    label: const Text('Mencurigakan'),
                    selected: vm.suspiciousOnly,
                    selectedColor: AppTheme.danger.withValues(alpha: 0.25),
                    onSelected: (_) => vm.toggleSuspiciousFilter(),
                  ),
                  const SizedBox(width: 8),
                  FilterChip(
                    label: const Text('Orang'),
                    selected: vm.selectedCategory == 'person',
                    onSelected: (_) => vm.setCategoryFilter('person'),
                  ),
                  const SizedBox(width: 8),
                  FilterChip(
                    label: const Text('Kendaraan'),
                    selected: vm.selectedCategory == 'vehicle',
                    onSelected: (_) => vm.setCategoryFilter('vehicle'),
                  ),
                  const SizedBox(width: 8),
                  FilterChip(
                    label: const Text('Hewan'),
                    selected: vm.selectedCategory == 'animal',
                    onSelected: (_) => vm.setCategoryFilter('animal'),
                  ),
                ],
              ),
            ),
            Expanded(
              child: vm.loadingEvents && vm.events.isEmpty
                  ? const Center(child: CircularProgressIndicator())
                  : vm.events.isEmpty
                      ? const Center(
                          child: Text(
                            'Belum ada kejadian yang cocok.',
                            style: TextStyle(color: Colors.grey),
                          ),
                        )
                      : RefreshIndicator(
                          onRefresh: () => vm.loadEvents(reset: true),
                          child: ListView.separated(
                            padding: const EdgeInsets.all(16),
                            itemCount: vm.events.length + (vm.hasMoreEvents ? 1 : 0),
                            separatorBuilder: (_, __) => const SizedBox(height: 12),
                            itemBuilder: (context, idx) {
                              if (idx == vm.events.length) {
                                return Center(
                                  child: OutlinedButton(
                                    onPressed: vm.loadingEvents
                                        ? null
                                        : () => vm.loadEvents(reset: false),
                                    child: Text(
                                      'Muat lebih banyak (${vm.events.length} / ${vm.totalEvents})',
                                    ),
                                  ),
                                );
                              }
                              return _buildEventCard(context, vm.events[idx]);
                            },
                          ),
                        ),
            ),
          ],
        );
      },
    );
  }
}
