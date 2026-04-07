Feature: Game Recommendations
  As a user with a gaming library
  I want to see personalised recommendations from my backlog
  So that I know which game to play next

  Scenario: Recommendations page loads
    Given I am authenticated as a user with recommendations
    When I navigate to the Recommendations page
    Then the page heading is visible
    And recommendation cards are displayed

  Scenario: Each recommendation card shows a match percentage
    Given I am authenticated as a user with recommendations
    When I navigate to the Recommendations page
    Then each recommendation card shows a percentage score

  Scenario: Each recommendation shows HLTB time estimates
    Given I am authenticated as a user with recommendations that have HLTB data
    When I navigate to the Recommendations page
    Then HLTB Story time is visible on recommendation cards

  Scenario: AI explanation can be requested
    Given I am authenticated as a user with recommendations
    When I navigate to the Recommendations page
    And I click "Why you'd like this" on the first recommendation
    Then an AI explanation section expands

  Scenario: Mood search input is present
    Given I am authenticated as a user
    When I navigate to the Recommendations page
    Then a mood search input is visible on the page

  Scenario: Refreshing recommendations triggers a loading state
    Given I am authenticated as a user with recommendations
    When I navigate to the Recommendations page
    And I click the Refresh Recommendations button
    Then a loading or refreshing state is shown
