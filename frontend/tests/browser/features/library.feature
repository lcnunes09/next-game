Feature: Game Library
  As a logged-in Steam user
  I want to browse and manage my game library
  So that I can track which games I've played, am playing, or have in my backlog

  Scenario: Library page loads with navigation
    Given I am authenticated as a user with a library
    When I navigate to the Library page
    Then the page title shows "NEXTGAME"
    And the navigation bar is visible
    And the library filter bar is present

  Scenario: Search filters the visible games
    Given I am authenticated as a user with a library containing "The Witcher 3"
    When I navigate to the Library page
    And I type "Witcher" in the search box
    Then only games matching "Witcher" are displayed

  Scenario: Clearing search shows all games
    Given I am authenticated as a user with a library
    When I navigate to the Library page
    And I type "xyz123abc" in the search box
    And I clear the search box
    Then all games are visible again

  Scenario: Filtering by status tab
    Given I am authenticated as a user with games in multiple statuses
    When I navigate to the Library page
    And I click the "Backlog" filter tab
    Then only Backlog games are shown

  Scenario: Game card shows playtime
    Given I am authenticated as a user with a library
    When I navigate to the Library page
    Then each game card shows playtime information

  Scenario: Game count updates on filter
    Given I am authenticated as a user with a library
    When I navigate to the Library page
    Then the game count display matches the visible games

  Scenario: Keyboard navigation is possible through game cards
    Given I am authenticated as a user with a library
    When I navigate to the Library page
    Then I can Tab to interactive elements in the filter bar
