Feature: AI Gaming Chat
  As a user who wants gaming advice
  I want to chat with an AI assistant that knows my library
  So that I can get personalised recommendations and tips

  Scenario: Chat page loads with empty state
    Given I am authenticated as a user
    When I navigate to the Chat page
    Then the chat input field is visible
    And a "New chat" or prompt area is present

  Scenario: Chat sessions sidebar is visible
    Given I am authenticated as a user
    When I navigate to the Chat page
    Then the sessions sidebar is displayed

  Scenario: A new chat session can be started
    Given I am authenticated as a user
    When I navigate to the Chat page
    And I click the "New Chat" button
    Then a new chat session input area is focused

  Scenario: Chat input accepts text
    Given I am authenticated as a user
    When I navigate to the Chat page
    And I type "What game should I play next?" in the chat input
    Then the send button becomes active or the text appears in the input
