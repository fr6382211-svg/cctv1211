import 'package:flutter/material.dart';
import 'data/repositories/cctv_repository.dart';
import 'data/services/cctv_api_service.dart';
import 'ui/core/app_theme.dart';
import 'ui/features/auth/auth_view_model.dart';
import 'ui/features/auth/login_view.dart';
import 'ui/features/dashboard/dashboard_view_model.dart';
import 'ui/features/dashboard/home_shell.dart';

void main() {
  WidgetsFlutterBinding.ensureInitialized();
  final repository = CctvRepository(api: CctvApiService());
  final authVm = AuthViewModel(repository: repository)..initialize();
  runApp(CctvSatpamApp(repository: repository, authViewModel: authVm));
}

class CctvSatpamApp extends StatefulWidget {
  final CctvRepository repository;
  final AuthViewModel authViewModel;

  const CctvSatpamApp({
    super.key,
    required this.repository,
    required this.authViewModel,
  });

  @override
  State<CctvSatpamApp> createState() => _CctvSatpamAppState();
}

class _CctvSatpamAppState extends State<CctvSatpamApp> {
  DashboardViewModel? _dashboardVm;

  DashboardViewModel _ensureDashboardVm() {
    return _dashboardVm ??= DashboardViewModel(
      repository: widget.repository,
      onUnauthorized: () {
        _disposeDashboardVm();
        widget.authViewModel.logout();
      },
    );
  }

  void _disposeDashboardVm() {
    _dashboardVm?.dispose();
    _dashboardVm = null;
  }

  @override
  void dispose() {
    _disposeDashboardVm();
    widget.authViewModel.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'CCTV Satpam',
      debugShowCheckedModeBanner: false,
      theme: AppTheme.light(),
      darkTheme: AppTheme.dark(),
      themeMode: ThemeMode.dark,
      home: ListenableBuilder(
        listenable: widget.authViewModel,
        builder: (context, _) {
          final auth = widget.authViewModel;
          if (auth.initializing) {
            return const Scaffold(
              body: Center(child: CircularProgressIndicator()),
            );
          }
          if (!auth.isAuthenticated) {
            _disposeDashboardVm();
            return LoginView(viewModel: auth);
          }
          return HomeShell(
            viewModel: _ensureDashboardVm(),
            onLogout: () {
              _disposeDashboardVm();
              auth.logout();
            },
          );
        },
      ),
    );
  }
}
