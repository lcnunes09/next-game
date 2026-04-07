Feature: Settings
  As a user
  I want to manage my account and library preferences
  So that I can customise my experience

  Scenario: Settings page loads
    Given I am authenticated as a user
    When I navigate to the Settings page
    Then the Settings page renders without error
    And the Profile section is visible

  Scenario: Hidden games section is present
    Given I am authenticated as a user
    When I navigate to the Settings page
    And I navigate to the "Hidden Games" section
    Then the hidden games panel is displayed

  Scenario: Categories section allows toggling status visibility
    Given I am authenticated as a user
    When I navigate to the Settings page
    And I navigate to the "Categories" section
    Then status toggles for each game status are visible

  Scenario: Performance panel shows Web Vitals
    Given I am authenticated as a user
    When I navigate to the Settings page
    And I navigate to the "Performance" section
    Then the performance metrics panel is displayed

  Scenario: AI Dataset section is present
    Given I am authenticated as a user
    When I navigate to the Settings page
    And I navigate to the "AI Dataset" section
    Then dataset coverage information is visible
