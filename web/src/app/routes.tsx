import { Link, type RouteObject } from "react-router";
import { Page, PRODUCT_NAME } from "./Page";
import { Shell } from "./Shell";

function Home() {
  return <Page title={PRODUCT_NAME} />;
}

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
    children: [
      { index: true, Component: Home },
      { path: "*", Component: NotFound },
    ],
  },
];
