// Every word a parent reads that is bundled with this web client, in one place
// so that it can be reviewed. Consent and saving texts come from the server;
// reviewer-owned lines are in register.ts.

/** DRAFT COPY from docs/spec/flows (F01 and F06), as written there. Test version only. */
export const DRAFT = {
  signInDown: "Sign-in isn't working right now. Please try again.",
  notSaved: "Not saved. Try again.",
  nicknameHint: "A nickname is fine — no full name needed.",
  ageOutOfRange: "This version covers children aged 5 to 15.",
  ageNotCoveredYet:
    "We don't cover this age yet. If you're worried about safety, Talk can still point you to help.",
  outOfCohort: (alias: string) =>
    `${alias} is now outside the ages this app covers. Their records stay until you delete them.`,
  nicknameTaken: (alias: string) => `You already have a child called ${alias}.`,
  noContactsYet: (country: string) => `We don't have verified contacts for ${country} yet.`,
  countryUse: "Used only to show verified safety contacts.",
  addChildForGuidance: "Add a child to get guidance",
  addFirstChild: "Add your first child",
  paused: "Saving is off, so Parvarish has stopped.",
} as const;

/** Approved with the T3 plan (section 4, 25 December 2026). */
export const PLANNED = {
  useEmailCode: "Google sign-in works with Gmail addresses. Please use an email code instead.",
  googleCancelled: "Google sign-in wasn't finished. Nothing has changed.",
  // The plan's words, plus Gmail and the code: a new account that isn't Gmail
  // may be refused by the sign-in service itself, and comes back as a failure.
  googleFailed:
    "Google sign-in isn't working right now. It works only with Gmail addresses. You can use an email code instead.",
  continueWithGoogle: "Continue with Google",
} as const;

/** Short interface labels written by the frontend builder. Not reviewed. */
export const WORDS = {
  oneMoment: "One moment…",
  stillTrying: "This is taking longer than usual. Still trying…",
  tryAgain: "Try again",
  unavailableTitle: "Can't connect right now",
  loadFailed: "We couldn't load this. Please try again.",
  continue: "Continue",
  cancel: "Cancel",
  back: "Back",
  save: "Save",
  saving: "Saving…",
  saveAndContinue: "Save and continue",
  skip: "Skip for now",
  signOut: "Sign out",
  step: (step: number) => `Step ${String(step)} of 4`,
  changedElsewhere:
    "This was changed somewhere else. Here is how it is now. Please make your change again.",

  tagline: "Practical, everyday support for parents of children aged 5 to 15.",
  welcomePoints: [
    "Built for busy days: short steps, plain words",
    "About your child, only a nickname, birth month and birth year",
    "You choose whether your conversations are saved",
  ],
  createAccount: "Create account",
  signIn: "Sign in",
  signInFirst: "You need to sign in before you can use any part of Parvarish.",

  signInTitle: "Sign in or create an account",
  or: "or",
  gmailOnly: "For Gmail addresses.",
  finishInWindow: "Finish signing in with Google in the other window.",
  windowBlocked:
    "Your browser stopped the Google window from opening. An email code works here, and keeps what you've typed.",
  leaveWarning: "Or go to Google in this page, but what you've typed here will be lost.",
  googleHere: "Go to Google in this page",
  closeWindow: "You can close this window.",
  promptTitle: "Please sign in again",
  promptText: "Your sign-in has ended. Your page is still open, with anything you typed.",
  promptLeave: "Leave without saving",
  signInToSave: "Not saved yet. Sign in again, then save.",
  signInIntro: "Two ways in, and no password to remember.",
  email: "Email address",
  emailInvalid: "Enter your full email address, for example name@example.com.",
  sendCode: "Email me a code",
  sending: "Sending…",
  emailWorksEverywhere: "Works with any email address, in every browser.",
  tooMany: "Too many tries. Please wait a few minutes, then try again.",
  methodNotAllowed: "That way of signing in doesn't work here. Please use an email code.",
  signInEnded: "You've been signed out. Please sign in again.",

  codeTitle: "Enter your code",
  codeSentTo: "We've sent a code to",
  code: "Code from the email",
  codeInvalid: "Enter the code from the email. It has only digits, at least 6.",
  codeWrong: "That code didn't work. It may be mistyped or too old. Check it, or ask for a new one.",
  checking: "Checking…",
  codeWait: "No email yet? Look in your spam folder. You can ask for a new code after a minute.",
  codeLate: "No email yet? Look in your spam folder, or ask for a new code.",
  newCode: "Send a new code",
  newCodeSent: "We've sent a new code. Use the newest email.",
  otherEmail: "Use a different email",

  consentTitle: "Before you start",
  consentIntro: "Please read each one and tick it if you agree.",
  consentChanged:
    "Some wording has changed since you agreed. Please read it again. Nothing has been deleted.",
  consentJustChanged: "The wording has just changed. Please read it again.",
  signedInAs: "Signed in as",
  otherSignIn: "Use a different sign-in",
  tickThis: "Please tick this to continue.",
  agree: "Agree and continue",
  disagree: "I don't agree",
  declinedTitle: "You can't continue without agreeing",
  declinedText: "Parvarish needs your agreement to all of these. You can read them again, or sign out.",
  readAgain: "Go back and read again",
  deleteAccount: "Delete account",
  deleteUnavailable: "Deleting your account isn't available in this test version.",

  savingTitle: "Saving your conversations",
  savingIntro: "It's your choice. Here is exactly what is kept each way.",
  savingChanged:
    "This wording has changed since you chose. Please choose again. Nothing has been deleted.",
  saveOn: "Save my conversations",
  saveOff: "Don't save",
  messagesKeptFor: "Messages are kept for",

  preferencesTitle: "Your preferences",
  preferencesIntro: "You can skip this and keep what's already filled in.",
  country: "Country (optional)",
  noCountry: "Not chosen",
  checkins: "Show me check-ins",
  checkinsHint: "A short question in the app about how a step went.",
  hours: "Hours when check-ins may appear",
  from: "From",
  until: "Until",
  timeZone: (zone: string) => `Your time zone: ${zone}`,
  timeMissing: "Choose a time.",
  endBeforeStart: "Choose an end time later than the start time.",
  savedTitle: "Your preferences are saved",

  addChildTitle: "Add a child",
  changeChildTitle: "Change details",
  childIntro: "Three details, and nothing else.",
  nickname: "Nickname",
  nicknameMissing: "Enter a nickname.",
  nicknameTooLong: (max: number) => `Use a nickname of up to ${String(max)} characters.`,
  nicknameInvalid: "Use only letters, numbers, spaces, hyphens and apostrophes.",
  birthMonth: "Birth month",
  birthYear: "Birth year",
  chooseMonth: "Choose the month.",
  chooseYear: "Choose the year.",
  chooseOne: "Choose",
  childAlreadySaved:
    "This child was already saved with the details you entered first. You can change them here.",
  childSaved: "Saved.",

  readyTitle: "You're ready",
  savingOn: "Saving is on",
  yourChildren: "Your children",
  seeChildren: "See your children",
  talkLater: "Conversations aren't part of this test version yet.",
  childrenTitle: "Children",
  change: "Change",
  changeDetailsOf: (alias: string) => `Change ${alias}'s details`,
  born: (when: string) => `Born ${when}`,

  pausedTitle: "Parvarish is paused",
  pausedText: "You can still see and correct your children's details.",
  turnSavingOn: "Turn saving on",
  urgentHelp: "Urgent help",

  errorTitle: "Something went wrong",
  errorText: "That page didn't open. Anything already saved is still there.",
  startAgain: "Start again",
} as const;
