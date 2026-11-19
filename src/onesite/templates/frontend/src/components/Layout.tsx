import React, { useEffect, useState, useCallback } from 'react';
import { Menu as MenuIcon, X, LogOut, Settings, ShieldCheck, ChevronLeft, ChevronRight, ChevronDown } from 'lucide-react';
import { Outlet, Link, matchPath, Navigate, useLocation, useNavigate } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { GeneratedMenu, filterMenuByRole, findMenuItem, findMenuPath } from '../Menu';
import { cn } from '../lib/utils';
import { Button } from './ui/button';
import { AvatarFallback } from './ui/avatar-fallback';
import { NotificationBell } from './notification-bell';
import { Popover, PopoverContent, PopoverTrigger } from './ui/popover';
import { canReadSiteLicense, LicenseDetailsProvider, LicenseExpiryBanner, siteLicensePagePath } from '../SiteLicense';

type ThemeStyle = 'normal' | 'industrial' | 'neuron' | 'arco';

function useThemeStyle(): ThemeStyle {
  const [style, setStyle] = useState<ThemeStyle>(
    (document.documentElement.getAttribute('data-theme') as ThemeStyle) || 'normal'
  );
  useEffect(() => {
    const observer = new MutationObserver(() => {
      const v = document.documentElement.getAttribute('data-theme') as ThemeStyle;
      if (v) setStyle(v);
    });
    observer.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
    return () => observer.disconnect();
  }, []);
  return style;
}

const SIDEBAR_WIDTH = 'md:w-64';
const SIDEBAR_WIDTH_COLLAPSED = 'md:w-16';
const MAIN_MARGIN = 'md:ml-64';
const MAIN_MARGIN_COLLAPSED = 'md:ml-16';

// Theme-specific sidebar classes
const SIDEBAR_EXTRA: Record<ThemeStyle, string> = {
  normal: '',
  industrial: 'rounded-none',
  neuron: 'rounded-none',
  arco: 'rounded-none',
};

// Theme-specific active nav item
const NAV_ACTIVE: Record<ThemeStyle, string> = {
  normal: 'bg-primary/10 text-primary font-medium border-r-[3px] border-primary pr-[calc(1rem-3px)]',
  industrial: 'bg-primary text-primary-foreground border-l-[3px] border-accent pl-[calc(1rem-3px)]',
  neuron: 'bg-primary/10 text-primary font-semibold border-l-2 border-primary pl-[calc(1rem-2px)]',
  arco: 'bg-primary/15 text-primary font-semibold',
};
const NAV_INACTIVE: Record<ThemeStyle, string> = {
  normal: 'text-foreground/75 hover:bg-muted hover:text-primary border-r-[3px] border-transparent',
  industrial: 'hover:bg-accent hover:text-accent-foreground border-l-[3px] border-transparent',
  neuron: 'hover:bg-muted hover:text-foreground border-l-2 border-transparent',
  arco: 'text-slate-600 hover:bg-slate-100 hover:text-slate-900',
};
const NAV_ITEM_BASE: Record<ThemeStyle, string> = {
  normal: 'rounded-none',
  industrial: 'rounded-none',
  neuron: 'rounded-none',
  arco: 'rounded-md',
};

// Theme-specific header classes
const HEADER_EXTRA: Record<ThemeStyle, string> = {
  normal: 'border-b border-b-border shadow-[0_1px_4px_rgb(0_21_41_/_0.08)]',
  industrial: 'border-b-2 border-b-accent/30',
  neuron: 'border-b border-b-border',
  arco: 'border-b border-b-border shadow-none',
};

// Theme-specific logo area
const LOGO_AREA_EXTRA: Record<ThemeStyle, string> = {
  normal: 'border-b border-b-border',
  industrial: 'border-b-2 border-b-accent/40',
  neuron: 'border-b border-b-border',
  arco: 'border-b border-white/10',
};

const AppLayout: React.FC = () => {
  const { t } = useTranslation();
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [collapsed, setCollapsed] = useState(() => localStorage.getItem('sidebar_collapsed') === 'true');
  const [collapsedMenuGroup, setCollapsedMenuGroup] = useState<string | null>(null);
  const [openMenuGroups, setOpenMenuGroups] = useState<Record<string, boolean>>({});
  const location = useLocation();
  const navigate = useNavigate();
  const theme = useThemeStyle();

  const [userName, setUserName] = useState(localStorage.getItem('user_name') || 'Admin User');
  const [userAvatar, setUserAvatar] = useState(localStorage.getItem('user_avatar'));
  const [userRole, setUserRole] = useState(localStorage.getItem('user_role') || 'user');
  const [isOnline, setIsOnline] = useState(false);
  const fallbackProjectName = window.__ENV__?.PROJECT_NAME || import.meta.env.VITE_PROJECT_NAME || 'OneSite';
  const [projectName, setProjectName] = useState(
    () => localStorage.getItem('onesite_site_name') || fallbackProjectName
  );
  const fallbackLogo = window.__ENV__?.PROJECT_LOGO || import.meta.env.VITE_PROJECT_LOGO || '';
  const [logoUrl, setLogoUrl] = useState(
    () => localStorage.getItem('onesite_site_logo') || fallbackLogo
  );

  const toggleCollapsed = useCallback(() => {
    setCollapsedMenuGroup(null);
    setCollapsed(prev => {
      const next = !prev;
      localStorage.setItem('sidebar_collapsed', String(next));
      return next;
    });
  }, []);

  const handleLogout = () => {
    localStorage.removeItem('token');
    localStorage.removeItem('user_role');
    navigate('/login');
  };

  useEffect(() => {
    const sync = () => {
      setUserName(localStorage.getItem('user_name') || 'Admin User');
      setUserAvatar(localStorage.getItem('user_avatar'));
      setUserRole(localStorage.getItem('user_role') || 'user');
    };
    sync();
    window.addEventListener('onesite:user_updated', sync as any);
    window.addEventListener('storage', sync);
    return () => {
      window.removeEventListener('onesite:user_updated', sync as any);
      window.removeEventListener('storage', sync);
    };
  }, []);

  useEffect(() => {
    const syncSiteName = (event?: Event) => {
      const updatedName = (event as CustomEvent<string> | undefined)?.detail;
      setProjectName(
        updatedName || localStorage.getItem('onesite_site_name') || fallbackProjectName
      );
    };
    window.addEventListener('onesite:site_name_updated', syncSiteName);
    window.addEventListener('storage', syncSiteName);
    return () => {
      window.removeEventListener('onesite:site_name_updated', syncSiteName);
      window.removeEventListener('storage', syncSiteName);
    };
  }, [fallbackProjectName]);

  useEffect(() => {
    const syncSiteLogo = (event?: Event) => {
      const updatedLogo = (event as CustomEvent<string> | undefined)?.detail;
      setLogoUrl(
        updatedLogo || localStorage.getItem('onesite_site_logo') || fallbackLogo
      );
    };
    window.addEventListener('onesite:site_logo_updated', syncSiteLogo);
    window.addEventListener('storage', syncSiteLogo);
    return () => {
      window.removeEventListener('onesite:site_logo_updated', syncSiteLogo);
      window.removeEventListener('storage', syncSiteLogo);
    };
  }, [fallbackLogo]);

  // Close mobile sidebar on route change
  useEffect(() => {
    setSidebarOpen(false);
    setCollapsedMenuGroup(null);
  }, [location.pathname]);

  const isCollapsed = collapsed;
  const isNormal = theme === 'normal';
  const isNeuron = theme === 'neuron';
  const isArco = theme === 'arco';

  const sidebarWidth = isCollapsed ? SIDEBAR_WIDTH_COLLAPSED : isNormal ? 'md:w-56' : SIDEBAR_WIDTH;
  const mainMargin = isCollapsed ? MAIN_MARGIN_COLLAPSED : isNormal ? 'md:ml-56' : MAIN_MARGIN;

  const logoLink = window.__ENV__?.LOGO_LINK || import.meta.env.VITE_LOGO_LINK || '/dashboard';

  const menuItems = filterMenuByRole(GeneratedMenu, userRole);
  const activeMenuItem = findMenuItem(menuItems, location.pathname);
  const activeMenuPath = findMenuPath(menuItems, location.pathname);
  const token = localStorage.getItem('token');
  const showLicenseLink = canReadSiteLicense(userRole, token);
  if (showLicenseLink && location.pathname === '/settings' && location.hash === '#site-license') {
    return <Navigate to={siteLicensePagePath} replace />;
  }
  const systemLinks = [
    ...(showLicenseLink
      ? [{ path: siteLicensePagePath, label: 'license.page_title', icon: ShieldCheck }]
      : []),
    { path: '/settings', label: 'common.settings', icon: Settings },
  ];
  const activeSystemLink = systemLinks.find(({ path }) => matchPath(path, location.pathname));
  const activePageName = activeMenuItem
    ? t(activeMenuItem.label)
    : activeSystemLink
      ? t(activeSystemLink.label)
      : t('common.dashboard', 'Dashboard');

  return (
    <div className={cn("h-screen overflow-hidden flex", isNormal && "ant-admin-shell", isArco && "arco-shell")}>
      {/* Mobile overlay */}
      {sidebarOpen && (
        <div
          data-app-navigation
          className="fixed inset-0 z-40 bg-black/50 md:hidden"
          onClick={() => setSidebarOpen(false)}
        />
      )}

      {/* Sidebar */}
      <aside
        data-app-navigation
        className={cn(
          "fixed inset-y-0 left-0 z-50 bg-card transition-transform duration-300 ease-in-out transform md:translate-x-0",
          sidebarWidth,
          SIDEBAR_EXTRA[theme],
          isNormal && "ant-admin-sider",
          isArco && "arco-sider",
          sidebarOpen ? "translate-x-0" : "-translate-x-full"
        )}
      >
        {/* Logo area */}
        <div className={cn("h-16 flex items-center px-4 border-b", LOGO_AREA_EXTRA[theme], isNormal && "ant-admin-brand", isNeuron && "neuron-brand-area h-[72px] px-5", isArco && "arco-brand", isCollapsed ? "justify-center" : "justify-between")}>
          {isNeuron ? (
            <Link to={logoLink} className="neuron-brand min-w-0 no-underline">
              {logoUrl ? (
                <img src={logoUrl} alt={projectName} className={cn("neuron-project-logo", isCollapsed && "neuron-project-logo--collapsed")} />
              ) : (
                <span className="neuron-mark" aria-hidden="true">
                  <><i /><i /><i /></>
                </span>
              )}
              {!isCollapsed && (
                <span className="neuron-brand-copy">
                  <strong className="truncate">{projectName}</strong>
                  <small>NEURAL OPERATIONS</small>
                </span>
              )}
            </Link>
          ) : (
            <Link to={logoLink} className="flex items-center gap-3 min-w-0 no-underline">
              {isCollapsed ? (
                <div className="flex-shrink-0">
                  {logoUrl ? (
                    <img src={logoUrl} alt="Logo" className="h-8 w-8 rounded-lg object-contain" />
                  ) : (
                    <div className={cn("h-8 w-8 rounded-lg bg-primary/10 flex items-center justify-center text-primary font-bold text-sm", isArco && "arco-logo-mark")}>
                      {projectName.charAt(0).toUpperCase()}
                    </div>
                  )}
                </div>
              ) : (
                <div className="flex items-center gap-3 min-w-0">
                  {logoUrl ? (
                    <img src={logoUrl} alt="Logo" className="h-8 w-8 rounded-lg object-contain flex-shrink-0" />
                  ) : (
                    <div className={cn("h-8 w-8 rounded-lg bg-primary/10 flex items-center justify-center text-primary font-bold text-sm flex-shrink-0", isArco && "arco-logo-mark")}>
                      {projectName.charAt(0).toUpperCase()}
                    </div>
                  )}
                  <span className="text-xl font-bold truncate">{projectName}</span>
                </div>
              )}
            </Link>
          )}
          {!isCollapsed && (
            <Button variant="ghost" size="icon" className="md:hidden flex-shrink-0" onClick={() => setSidebarOpen(false)}>
              <X className="h-5 w-5" />
            </Button>
          )}
        </div>

        {/* Navigation */}
        <nav className={cn("flex-1 overflow-y-auto py-4", isNormal && "ant-admin-menu", isNeuron && "neuron-nav", isArco && "arco-nav", isCollapsed ? "px-2" : isNormal ? "px-0" : "px-4")}>
          {!isCollapsed && (
            <div className={cn("px-4 py-2 text-[0.65rem] font-semibold uppercase tracking-[0.12em] text-muted-foreground", isNeuron && "neuron-nav-heading")}>
              {isNeuron ? <><span>01</span> OPERATIONS</> : t('common.navigation', 'Navigation')}
            </div>
          )}

          <div className={cn("space-y-1", isNormal && "space-y-0")}>
            {menuItems.map((item: any) => {
              if (item.type === 'group') {
                const containsActiveItem = activeMenuPath.some(node => node.key === item.key);
                const isOpen = openMenuGroups[item.key] ?? (item.defaultOpen || containsActiveItem);
                const children = (
                  <>
                    {item.children.map((child: any) => {
                      const isChildActive = activeMenuItem?.key === child.key;
                      return (
                        <Link
                          key={child.key}
                          to={child.key}
                          onClick={() => setCollapsedMenuGroup(null)}
                          aria-current={isChildActive ? 'page' : undefined}
                          className={cn(
                            "menu-nav-group-child flex items-center gap-2 py-2 text-sm transition-all duration-150",
                            isCollapsed ? "px-3" : "pl-5 pr-4",
                            isNeuron && "neuron-nav-item",
                            isArco && "arco-nav-item",
                            isChildActive ? NAV_ACTIVE[theme] : NAV_INACTIVE[theme]
                          )}
                        >
                          {child.icon}
                          <span className="font-medium">{t(child.label)}</span>
                        </Link>
                      );
                    })}
                  </>
                );
                if (isCollapsed) {
                  return (
                    <Popover
                      key={item.key}
                      open={collapsedMenuGroup === item.key}
                      onOpenChange={open => setCollapsedMenuGroup(open ? item.key : null)}
                    >
                      <PopoverTrigger asChild>
                        <button
                          type="button"
                          aria-label={t(item.label)}
                          title={t(item.label)}
                          className={cn(
                            "relative w-full flex items-center justify-center py-2.5 transition-colors",
                            NAV_ITEM_BASE[theme],
                            containsActiveItem ? "bg-primary/10 text-primary" : NAV_INACTIVE[theme],
                            "px-0"
                          )}
                        >
                          {item.icon}
                          <ChevronRight className="absolute right-0.5 h-2.5 w-2.5" aria-hidden="true" />
                        </button>
                      </PopoverTrigger>
                      <PopoverContent
                        side="right"
                        align="start"
                        sideOffset={12}
                        aria-label={t(item.label)}
                        className="w-56 max-w-[calc(100vw-2rem)] max-h-[var(--radix-popover-content-available-height)] overflow-y-auto p-1"
                      >
                        <div className="border-b px-3 py-2 text-sm font-semibold">{t(item.label)}</div>
                        <div className="py-1">{children}</div>
                      </PopoverContent>
                    </Popover>
                  );
                }
                return (
                  <div
                    key={item.key}
                    className={cn(
                      "menu-nav-group mb-1",
                      isOpen && "menu-nav-group--open"
                    )}
                  >
                    <button
                      type="button"
                      aria-expanded={isOpen}
                      onClick={() => {
                        setOpenMenuGroups(groups => ({ ...groups, [item.key]: !isOpen }));
                      }}
                      className={cn(
                        "w-full flex items-center transition-all duration-150",
                        isNeuron && "neuron-nav-item",
                        isArco && "arco-nav-item",
                        NAV_ITEM_BASE[theme],
                        "space-x-2 px-4 py-2 menu-nav-group-trigger",
                        // A group's active descendant keeps the group expanded,
                        // but only the matching child represents the current page.
                        NAV_INACTIVE[theme]
                      )}
                    >
                      {item.icon}
                      <span className="flex-1 text-left text-sm font-medium">{t(item.label)}</span>
                      <ChevronDown className={cn("h-4 w-4 text-muted-foreground transition-transform", isOpen && "rotate-180")} />
                    </button>
                    {isOpen && (
                      <div className={cn(
                        "menu-nav-group-children ml-4 border-l py-0.5",
                        isNormal ? "border-border/60" : theme === 'industrial' ? "border-accent/40" : "border-primary/25"
                      )}>
                        {children}
                      </div>
                    )}
                  </div>
                );
              }
              return (
                <Link
                  key={item.key}
                  to={item.key}
                  title={isCollapsed ? t(item.label) : undefined}
                  className={cn(
                    "flex items-center transition-all duration-150",
                    isNeuron && "neuron-nav-item",
                    isArco && "arco-nav-item",
                    NAV_ITEM_BASE[theme],
                    isCollapsed
                      ? "justify-center py-2.5 px-0"
                      : "space-x-2 px-4 py-2",
                    location.pathname === item.key
                      ? NAV_ACTIVE[theme]
                      : NAV_INACTIVE[theme]
                  )}
                >
                  {item.icon}
                  {!isCollapsed && <span className="text-sm font-medium">{t(item.label)}</span>}
                </Link>
              );
            })}
          </div>

          {/* System section */}
          <div className={cn("mt-4 pt-4 border-t", isCollapsed && "border-t-border/30")}>
            {!isCollapsed && (
              <div className={cn("px-4 py-1 text-[0.65rem] font-semibold uppercase tracking-[0.12em] text-muted-foreground", isNeuron && "neuron-nav-heading")}>
                {isNeuron ? <><span>02</span> SYSTEM</> : t('common.system', 'System')}
              </div>
            )}
            {systemLinks.map(({ path, label, icon: Icon }) => {
              const active = activeSystemLink?.path === path;
              const title = t(label);
              return (
                <Link
                  key={path}
                  to={path}
                  aria-current={active ? 'page' : undefined}
                  aria-label={isCollapsed ? title : undefined}
                  title={isCollapsed ? title : undefined}
                  className={cn(
                    "flex items-center transition-all duration-150",
                    isNeuron && "neuron-nav-item",
                    isArco && "arco-nav-item",
                    NAV_ITEM_BASE[theme],
                    isCollapsed
                      ? "justify-center py-2.5 px-0"
                      : "space-x-2 px-4 py-2",
                    active ? NAV_ACTIVE[theme] : NAV_INACTIVE[theme]
                  )}
                >
                  <Icon aria-hidden="true" className="h-4 w-4" />
                  {!isCollapsed && <span className="text-sm font-medium">{title}</span>}
                </Link>
              );
            })}
          </div>
        </nav>

        {/* Collapse toggle (desktop only) */}
        <div className={cn("hidden md:flex border-t p-2", isCollapsed ? "justify-center" : "justify-end")}>
          <Button
            variant="ghost"
            size="icon"
            onClick={toggleCollapsed}
            className="h-8 w-8 text-muted-foreground hover:text-foreground"
            title={isCollapsed ? t('common.expand', 'Expand') : t('common.collapse', 'Collapse')}
          >
            {isCollapsed ? <ChevronRight className="h-4 w-4" /> : <ChevronLeft className="h-4 w-4" />}
          </Button>
        </div>
      </aside>

      {/* Main Content */}
      <div className={cn("flex-1 flex flex-col min-w-0 min-h-0", mainMargin)}>
        <header className={cn("h-16 bg-card flex items-center px-4 justify-between sticky top-0 z-40", HEADER_EXTRA[theme], isNormal && "ant-admin-header", isNeuron && "neuron-header h-[72px] px-5 md:px-7", isArco && "arco-header px-5 md:px-7")}>
            <div className="flex items-center gap-2">
              <Button variant="ghost" size="icon" className="md:hidden" onClick={() => setSidebarOpen(true)}>
                  <MenuIcon className="h-5 w-5" />
              </Button>
              {isNeuron && (
                <div className="neuron-breadcrumbs hidden sm:flex">
                  <span>{projectName.toUpperCase()}</span>
                  {activeMenuPath.length > 0 ? activeMenuPath.map((item, index) => (
                    <React.Fragment key={item.key}>
                      <i>/</i>
                      {index === activeMenuPath.length - 1
                        ? <b>{t(item.label)}</b>
                        : <span>{t(item.label)}</span>}
                    </React.Fragment>
                  )) : <>
                    <i>/</i>
                    <b>{activePageName}</b>
                  </>}
                </div>
              )}
            </div>
            <div className="flex items-center space-x-2">
                <NotificationBell onStatusChange={setIsOnline} />
                <Button variant="ghost" type="button" onClick={() => navigate('/profile')} className={cn("h-10 px-2", isNeuron && "neuron-user-control")}>
                    <AvatarFallback name={userName} src={userAvatar} size={32} isOnline={isOnline} />
                    <span className="ml-2 text-sm text-muted-foreground hidden sm:inline">{userName}</span>
                </Button>
                <Button variant="ghost" size="icon" onClick={handleLogout} title={t('common.logout')}>
                    <LogOut className="h-5 w-5" />
                </Button>
            </div>
        </header>
        <LicenseDetailsProvider userRole={userRole} token={token}>
          <LicenseExpiryBanner />
          <main className={cn("flex-1 min-h-0 p-6 overflow-auto", isNormal && "ant-admin-content", isNeuron && "neuron-workspace px-5 py-6 md:px-8 md:py-7", isArco && "arco-workspace px-5 py-5 md:px-7 md:py-6")}>
            <Outlet />
          </main>
        </LicenseDetailsProvider>
      </div>
    </div>
  );
};

export default AppLayout;
