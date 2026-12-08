"""A menu bar icon macOS doesn't show (not allowed yet in System Settings, or the bar is full): the app says so, opens
the settings on request, and has a Dock icon with its menu meanwhile."""
from types import SimpleNamespace

import pytest

import pr_reviewer as m

SCREENS = [(0, 0, 1920, 1080), (-635, -982, 1512, 982)]  # an external display, and a MacBook's below it
NOTCH_RIGHT = 213  # where the right part of the MacBook's menu bar starts


def test_an_icon_behind_the_notch_is_parked():
    assert m.icon_parked((0, -22, 24, 22), SCREENS, NOTCH_RIGHT)  # where macOS puts one it doesn't show
    assert not m.icon_parked((400, -32, 24, 22), SCREENS, NOTCH_RIGHT)


def test_an_icon_off_every_screen_is_parked():
    assert m.icon_parked((0, 3000, 24, 22), SCREENS, None)
    assert not m.icon_parked((100, -22, 24, 22), SCREENS, None)  # a screen without a notch: the bar is there


def rect(x, y, w, h):
    return SimpleNamespace(origin=SimpleNamespace(x=x, y=y), size=SimpleNamespace(width=w, height=h))


def fake_item(icon_x, notch_right=NOTCH_RIGHT, icon_y=-22):
    """A status item at icon_x, on a screen whose right of the notch starts at notch_right (None: no notch)."""
    area = rect(notch_right or 0, -32, 664 if notch_right else 0, 32)
    screen = SimpleNamespace(auxiliaryTopRightArea=lambda: area)
    window = SimpleNamespace(screen=lambda: screen, frame=lambda: rect(icon_x, icon_y, 24, 22))
    return SimpleNamespace(button=lambda: SimpleNamespace(window=lambda: window))


class Policies:
    """NSApplication, noting the activation policies it is given."""
    def __init__(self):
        self.given = []

    def sharedApplication(self):
        return self

    def setActivationPolicy_(self, policy):
        self.given.append(policy)


@pytest.fixture
def watching(app, monkeypatch):
    """The app ready to watch its icon, with the screens, the explanation, the menu, the Dock and the timer replaced."""
    seen = SimpleNamespace(asked=[], answer=None, shown=[], opened=[], policies=Policies(), later=[], app=app)
    monkeypatch.setattr(m, "NSScreen", SimpleNamespace(screens=lambda: [SimpleNamespace(frame=lambda s=s: rect(*s))
                                                                       for s in SCREENS]))
    monkeypatch.setattr(m, "explain_hidden_icon", lambda: seen.asked.append(True) or seen.answer)
    monkeypatch.setattr(app, "show_menu", lambda: seen.shown.append(True))
    monkeypatch.setattr(m.subprocess, "Popen", lambda args: seen.opened.append(args))
    monkeypatch.setattr(m, "NSApplication", seen.policies)
    monkeypatch.setattr(m.AppHelper, "callLater", lambda seconds, f: seen.later.append(seconds))
    return seen


def test_the_app_knows_when_its_icon_is_hidden(watching):
    app = watching.app
    app._nsapp = SimpleNamespace(nsstatusitem=fake_item(0))
    assert app.icon_hidden()
    app._nsapp = SimpleNamespace(nsstatusitem=fake_item(400))
    assert not app.icon_hidden()
    app._nsapp = SimpleNamespace(nsstatusitem=fake_item(0, notch_right=None, icon_y=2000))  # off every screen
    assert app.icon_hidden()


def test_a_hidden_icon_gets_a_dock_icon_and_an_explanation(watching):
    watching.app._nsapp = SimpleNamespace(nsstatusitem=fake_item(0))
    watching.app._watch_icon()
    assert watching.policies.given == [m.NSApplicationActivationPolicyRegular]
    assert watching.asked == [True]
    assert watching.later == [m.ICON_CHECK_SECONDS]  # and it looks again


def test_the_explanation_can_open_the_menu_bar_settings(watching):
    watching.answer = "settings"
    watching.app._nsapp = SimpleNamespace(nsstatusitem=fake_item(0))
    watching.app._watch_icon()
    assert watching.opened == [["open", m.MENU_BAR_SETTINGS_URL]]
    assert watching.shown == []


def test_the_explanation_can_show_the_menu(watching):
    watching.answer = "menu"
    watching.app._nsapp = SimpleNamespace(nsstatusitem=fake_item(0))
    watching.app._watch_icon()
    assert watching.shown == [True]
    assert watching.opened == []


def test_the_explanation_comes_once_and_the_policy_only_when_it_changes(watching):
    watching.app._nsapp = SimpleNamespace(nsstatusitem=fake_item(0))
    watching.app._watch_icon()
    watching.app._watch_icon()
    assert len(watching.asked) == 1
    assert watching.policies.given == [m.NSApplicationActivationPolicyRegular]


def test_the_dock_icon_goes_when_the_icon_shows(watching):
    watching.app._nsapp = SimpleNamespace(nsstatusitem=fake_item(0))
    watching.app._watch_icon()
    watching.app._nsapp = SimpleNamespace(nsstatusitem=fake_item(400))  # allowed in System Settings
    watching.app._watch_icon()
    assert watching.policies.given == [m.NSApplicationActivationPolicyRegular,
                                       m.NSApplicationActivationPolicyAccessory]


def test_a_visible_icon_changes_nothing(watching):
    watching.app._nsapp = SimpleNamespace(nsstatusitem=fake_item(400))
    watching.app._watch_icon()
    assert watching.policies.given == []
    assert watching.asked == []
    assert watching.later == [m.ICON_CHECK_SECONDS]


def test_the_dock_menu_is_the_apps_menu_while_the_icon_is_hidden(watching, monkeypatch):
    app = watching.app
    monkeypatch.setattr(m, "RUNNING_APP", app)
    app._nsapp = SimpleNamespace(nsstatusitem=fake_item(0))
    assert m._dock_menu(None, None) is app.menu._menu
    app._nsapp = SimpleNamespace(nsstatusitem=fake_item(400))
    assert m._dock_menu(None, None) is None


def test_opening_the_app_again_shows_its_menu(app, monkeypatch):
    shown = []
    monkeypatch.setattr(m, "RUNNING_APP", app)
    monkeypatch.setattr(app, "show_menu", lambda: shown.append(True))
    assert m._reopened(None, None, False) is False  # no window to show: the menu is the app
    assert shown == [True]


def test_the_delegate_answers_the_reopen_event_and_gives_a_dock_menu():
    for selector in (b"applicationShouldHandleReopen:hasVisibleWindows:", b"applicationDockMenu:"):
        assert m.rumps_delegate.instancesRespondToSelector_(selector)
