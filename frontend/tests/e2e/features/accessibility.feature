Feature: Accessibility
  As a user who relies on assistive technology
  I want the application to follow WCAG 2.1 AA standards
  So that I can use the application regardless of my accessibility needs

  Scenario: Login page has no critical accessibility violations
    Given I am not logged in
    When I visit the login page
    Then the page has no critical WCAG 2.1 AA violations

  Scenario: Library page has no critical accessibility violations
    Given I am authenticated as a user with a library
    When I navigate to the Library page
    Then the page has no critical WCAG 2.1 AA violations

  Scenario: Recommendations page has no critical accessibility violations
    Given I am authenticated as a user with recommendations
    When I navigate to the Recommendations page
    Then the page has no critical WCAG 2.1 AA violations

  Scenario: Stats page has no critical accessibility violations
    Given I am authenticated as a user
    When I navigate to the Stats page
    Then the page has no critical WCAG 2.1 AA violations

  Scenario: Chat page has no critical accessibility violations
    Given I am authenticated as a user
    When I navigate to the Chat page
    Then the page has no critical WCAG 2.1 AA violations

  Scenario: Navigation bar links are keyboard accessible
    Given I am authenticated as a user with a library
    When I navigate to the Library page
    And I press Tab to navigate
    Then the navigation links receive focus in order

  Scenario: Filter bar tabs are keyboard navigable
    Given I am authenticated as a user with a library
    When I navigate to the Library page
    And I Tab to the filter bar
    Then the status filter tabs are reachable by keyboard

  Scenario: Modal dialog traps focus correctly
    Given I am authenticated as a user with a library
    When I navigate to the Library page
    And I open a game detail modal
    Then focus is trapped within the modal
    And pressing Escape closes the modal

  Scenario: Images have alternative text
    Given I am authenticated as a user with a library
    When I navigate to the Library page
    Then all images have non-empty alt attributes
