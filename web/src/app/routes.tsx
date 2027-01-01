import { Link, type RouteObject } from "react-router";
import {
  ChildrenPage,
  EditChildPage,
  FirstChildPage,
  NewChildPage,
} from "../features/children/pages";
import { ConsentPage } from "../features/onboarding/ConsentPage";
import { PausedPage } from "../features/onboarding/PausedPage";
import { PreferencesPage } from "../features/onboarding/PreferencesPage";
import { ReadyPage } from "../features/onboarding/ReadyPage";
import { SavingPage } from "../features/onboarding/SavingPage";
import { GoogleReturnPage, SignInPage, Welcome } from "../features/sign-in/pages";
import { SettingsPage } from "../features/settings/SettingsPage";
import { TalkPage } from "../features/talk/TalkPage";
import { ErrorPage } from "./ErrorPage";
import { Page } from "./Page";
import { ParentPages, Shell } from "./Shell";

function NotFound() {
  return (
    <Page title="Page not found">
      <Link className="button" to="/">
        Go to the home page
      </Link>
    </Page>
  );
}

export const routes: RouteObject[] = [
  {
    path: "/",
    Component: Shell,
    ErrorBoundary: ErrorPage,
    children: [
      { index: true, Component: Welcome },
      { path: "sign-in", Component: SignInPage },
      { path: "sign-in/google", Component: GoogleReturnPage },
      {
        Component: ParentPages,
        children: [
          { path: "start/consent", Component: ConsentPage },
          { path: "start/saving", Component: SavingPage },
          { path: "start/preferences", Component: PreferencesPage },
          { path: "start/child", Component: FirstChildPage },
          { path: "home", Component: ReadyPage },
          // Takes the place of /home once the server answers messages (T9 step 3).
          { path: "talk", Component: TalkPage },
          { path: "settings", Component: SettingsPage },
          { path: "paused", Component: PausedPage },
          { path: "children", Component: ChildrenPage },
          { path: "children/new", Component: NewChildPage },
          { path: "children/:childId", Component: EditChildPage },
        ],
      },
      { path: "*", Component: NotFound },
    ],
  },
];
