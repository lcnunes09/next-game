Feature: Game Recommendations
  As a user with a backlog
  I want personalised game recommendations
  So that I know which backlog game to play next

  Background:
    Given a user with steam_id "76561198000000001" exists in the system

  Scenario: No recommendations for user with empty library
    When I request recommendations for steam_id "76561198000000001"
    Then the response status is 200
    And the response is an empty list

  Scenario: Stored recommendations are returned
    Given the user has a stored recommendation for steam_appid 570 with score 0.85
    When I request recommendations for steam_id "76561198000000001"
    Then the response status is 200
    And the recommendations contain an entry for steam_appid 570
    And the recommendation score is approximately 0.85

  Scenario: Recommendations are ordered by score descending
    Given the user has a stored recommendation for steam_appid 100 with score 0.6
    And the user has a stored recommendation for steam_appid 200 with score 0.9
    And the user has a stored recommendation for steam_appid 300 with score 0.75
    When I request recommendations for steam_id "76561198000000001"
    Then the response status is 200
    And the recommendations are ordered by score descending

  Scenario: Cached AI explanation is returned without regeneration
    Given the user has a stored recommendation for steam_appid 570 with score 0.85
    And the recommendation for steam_appid 570 has an explanation "You'd love this game."
    When I request an explanation for steam_appid 570 for steam_id "76561198000000001"
    Then the response status is 200
    And the explanation text is "You'd love this game."

  Scenario: Requesting explanation for unrecommended game returns 404
    When I request an explanation for steam_appid 99999 for steam_id "76561198000000001"
    Then the response status is 404

  Scenario: Recommendations before first sync returns empty list
    When I request recommendations for an unknown steam user
    Then the response status is 200
    And the response is an empty list
