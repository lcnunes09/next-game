Feature: Game Library Management
  As a Steam user
  I want to manage my game library
  So that I can track and organise my gaming progress

  Background:
    Given a user with steam_id "76561198000000001" exists in the system

  Scenario: Viewing an empty library
    When I request the library for steam_id "76561198000000001"
    Then the response status is 200
    And the response is an empty list

  Scenario: Library shows synced games
    Given the user has a game "The Witcher 3" with steam_appid 292030
    When I request the library for steam_id "76561198000000001"
    Then the response status is 200
    And the library contains a game named "The Witcher 3"

  Scenario: Library excludes hidden games by default
    Given the user has a game "Hidden Game" with steam_appid 111 that is hidden
    When I request the library for steam_id "76561198000000001"
    Then the response status is 200
    And the library does not contain a game named "Hidden Game"

  Scenario: Hidden games appear when explicitly requested
    Given the user has a game "Hidden Game" with steam_appid 111 that is hidden
    When I request the library for steam_id "76561198000000001" with include_hidden=true
    Then the response status is 200
    And the library contains a game named "Hidden Game"

  Scenario: Updating a game status to playing
    Given the user has a game "Elden Ring" with steam_appid 1245620
    When I update steam_appid 1245620 for steam_id "76561198000000001" with status "playing"
    Then the response status is 200
    And the game status is "playing"
    And the game status_locked is true

  Scenario: Setting a personal rating
    Given the user has a game "Portal 2" with steam_appid 620
    When I update steam_appid 620 for steam_id "76561198000000001" with personal_rating 9
    Then the response status is 200
    And the game personal_rating is 9

  Scenario: Rating validation rejects values above 10
    Given the user has a game "Portal 2" with steam_appid 620
    When I update steam_appid 620 for steam_id "76561198000000001" with personal_rating 11
    Then the response status is 422

  Scenario: Requesting library before first sync returns empty list
    When I request the library for an unknown steam user
    Then the response status is 200
    And the response is an empty list
