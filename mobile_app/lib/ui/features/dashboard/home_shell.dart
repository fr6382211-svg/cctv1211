import 'package:flutter/material.dart';
import 'analytics_tab.dart';
import 'dashboard_view_model.dart';
import 'events_tab.dart';
import 'live_tab.dart';

class HomeShell extends StatefulWidget {
  final DashboardViewModel viewModel;
  final VoidCallback onLogout;

  const HomeShell({
    super.key,
    required this.viewModel,
    required this.onLogout,
  });

  @override
  State<HomeShell> createState() => _HomeShellState();
}

class _HomeShellState extends State<HomeShell> {
  int _selectedIndex = 0;

  @override
  void initState() {
    super.initState();
    widget.viewModel.start();
  }

  @override
  Widget build(BuildContext context) {
    final pages = [
      LiveTab(viewModel: widget.viewModel),
      EventsTab(viewModel: widget.viewModel),
      AnalyticsTab(viewModel: widget.viewModel),
    ];

    return LayoutBuilder(
      builder: (context, constraints) {
        final isWide = constraints.maxWidth > 600;
        return Scaffold(
          appBar: AppBar(
            title: ListenableBuilder(
              listenable: widget.viewModel,
              builder: (context, _) {
                final st = widget.viewModel.status;
                final subtitle = st == null
                    ? 'Memuat status...'
                    : (st.instantAlarm
                        ? '🔔 MODE SIAGA PENUH'
                        : (st.tunnelActive ? '🟢 Live Tunnel Aktif' : 'CCTV Satpam'));
                return Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    const Text(
                      'CCTV Satpam',
                      style: TextStyle(fontSize: 17, fontWeight: FontWeight.bold),
                    ),
                    Text(
                      subtitle,
                      style: TextStyle(
                        fontSize: 11,
                        color: st?.instantAlarm == true ? Colors.redAccent : Colors.grey,
                      ),
                    ),
                  ],
                );
              },
            ),
            actions: [
              IconButton(
                tooltip: 'Segarkan',
                icon: const Icon(Icons.refresh_rounded),
                onPressed: () {
                  widget.viewModel.refreshStatus();
                  widget.viewModel.loadEvents(reset: true);
                  widget.viewModel.loadAnalytics();
                },
              ),
              IconButton(
                tooltip: 'Keluar',
                icon: const Icon(Icons.logout_rounded),
                onPressed: widget.onLogout,
              ),
            ],
          ),
          body: isWide
              ? Row(
                  children: [
                    NavigationRail(
                      selectedIndex: _selectedIndex,
                      onDestinationSelected: (idx) => setState(() => _selectedIndex = idx),
                      labelType: NavigationRailLabelType.all,
                      destinations: const [
                        NavigationRailDestination(
                          icon: Icon(Icons.videocam_outlined),
                          selectedIcon: Icon(Icons.videocam_rounded),
                          label: Text('Live'),
                        ),
                        NavigationRailDestination(
                          icon: Icon(Icons.shield_outlined),
                          selectedIcon: Icon(Icons.shield_rounded),
                          label: Text('Kejadian AI'),
                        ),
                        NavigationRailDestination(
                          icon: Icon(Icons.bar_chart_outlined),
                          selectedIcon: Icon(Icons.bar_chart_rounded),
                          label: Text('Analitik'),
                        ),
                      ],
                    ),
                    const VerticalDivider(thickness: 1, width: 1),
                    Expanded(child: pages[_selectedIndex]),
                  ],
                )
              : pages[_selectedIndex],
          bottomNavigationBar: isWide
              ? null
              : NavigationBar(
                  selectedIndex: _selectedIndex,
                  onDestinationSelected: (idx) => setState(() => _selectedIndex = idx),
                  destinations: const [
                    NavigationDestination(
                      icon: Icon(Icons.videocam_outlined),
                      selectedIcon: Icon(Icons.videocam_rounded),
                      label: 'Live',
                    ),
                    NavigationDestination(
                      icon: Icon(Icons.shield_outlined),
                      selectedIcon: Icon(Icons.shield_rounded),
                      label: 'Kejadian AI',
                    ),
                    NavigationDestination(
                      icon: Icon(Icons.bar_chart_outlined),
                      selectedIcon: Icon(Icons.bar_chart_rounded),
                      label: 'Analitik',
                    ),
                  ],
                ),
        );
      },
    );
  }
}
