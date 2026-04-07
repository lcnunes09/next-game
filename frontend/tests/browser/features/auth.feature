Feature: Authentication
  As a Steam user
  I want to log in with my Steam account
  So that I can access my personal gaming library

  Scenario: Login page is accessible to unauthenticated users
    Given I am not logged in
    When I visit the application root
    Then I am redirected to the login page
    And the login page contains a "Sign in with Steam" button

  Scenario: Unauthenticated access to protected routes is blocked
    Given I am not logged in
    When I try to navigate to "/library"
    Then I am redirected to the login page

  Scenario: Unauthenticated access to /stats is blocked
    Given I am not logged in
    When I try to navigate to "/stats"
    Then I am redirected to the login page

  Scenario: Unauthenticated access to /chat is blocked
    Given I am not logged in
    When I try to navigate to "/chat"
    Then I am redirected to the login page

  Scenario: Unauthenticated access to /recommendations is blocked
    Given I am not logged in
    When I try to navigate to "/recommendations"
    Then I am redirected to the login page

  Scenario: Login page itself is accessible without auth
    Given I am not logged in
    When I visit "/login"
    Then I see the login page without being redirected
